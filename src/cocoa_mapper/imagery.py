"""Find Sentinel-2 scenes and choose which ones to use."""

import logging
from collections import defaultdict

import geopandas as gpd
from pystac_client import Client
from shapely.geometry import shape
from shapely.ops import unary_union

from .config import ImageryConfig

log = logging.getLogger(__name__)

BOA_OFFSET = 1000  # added to reflectance by ESA since processing baseline 04.00
MIN_NEW_COVERAGE = 0.01  # a scene "adds coverage" if it fills 1% of its tile's area


def tile_id(item) -> str:
    """MGRS tile of a scene, such as 'MGRS-35NQA'."""
    code = item.properties.get("grid:code")
    return code or item.id.split("_")[1]


def baseline(item) -> float:
    return float(item.properties.get("s2:processing_baseline", 0))


def readable_scenes(items, assets: list[str]) -> list:
    """Drop scenes whose files need a paid AWS account.

    Earth Search lists free files with https:// links and requester-pays files
    with s3:// links, in the same collection.
    """
    return [
        i
        for i in items
        if all(a in i.assets and not i.assets[a].href.startswith("s3://") for a in assets)
    ]


def newest_versions(items) -> list:
    """Keep the newest processing of scenes that are listed more than once.

    Ids look like S2B_35NQA_20180309_1_L2A. The number tells versions apart, but
    also separate pieces of one pass, so entries with equal baselines all stay.
    """
    newest = defaultdict(float)
    for item in items:
        key = tuple(item.id.split("_")[:3])
        newest[key] = max(newest[key], baseline(item))
    return [i for i in items if baseline(i) == newest[tuple(i.id.split("_")[:3])]]


def boa_offset(item) -> int:
    """Amount to subtract so that old and new processing versions are comparable."""
    applied = item.properties.get("earthsearch:boa_offset_applied", False)
    return BOA_OFFSET if baseline(item) >= 4 and not applied else 0


def select_scenes(items, aoi_geom, scenes_per_tile: int) -> list:
    """Choose scenes separately for each tile so that the whole AOI is covered.

    Taking the N clearest scenes overall can leave entire tiles empty. Here each
    tile first gets the clearest scenes that extend its coverage (a satellite
    pass often covers only part of a tile), then the clearest remaining ones.
    """
    by_tile = defaultdict(list)
    for item in items:
        if shape(item.geometry).intersects(aoi_geom):
            by_tile[tile_id(item)].append(item)

    selected = []
    for tile in sorted(by_tile):
        candidates = sorted(by_tile[tile], key=lambda i: i.properties.get("eo:cloud_cover", 100))
        parts = {i.id: shape(i.geometry).intersection(aoi_geom) for i in candidates}
        target = unary_union(list(parts.values())).area
        covered, chosen = None, []
        for item in candidates:
            if len(chosen) == scenes_per_tile:
                break
            part = parts[item.id]
            new = part.area if covered is None else part.difference(covered).area
            if target and new / target > MIN_NEW_COVERAGE:
                chosen.append(item)
                covered = part if covered is None else covered.union(part)
        chosen_ids = {i.id for i in chosen}
        rest = [i for i in candidates if i.id not in chosen_ids]
        chosen += rest[: scenes_per_tile - len(chosen)]
        log.info("  %s: %d of %d scenes", tile, len(chosen), len(candidates))
        selected += chosen
    return selected


def search_scenes(aoi: gpd.GeoDataFrame, year: int, cfg: ImageryConfig) -> list:
    """Query the STAC API for one year and return the selected scenes."""
    aoi_geom = aoi.to_crs(4326).union_all()
    search = Client.open(cfg.stac_url).search(
        collections=[cfg.collection],
        bbox=aoi_geom.bounds,
        datetime=f"{year}-01-01/{year}-12-31",
        query={"eo:cloud_cover": {"lt": cfg.max_cloud}},
    )
    found = list(search.items())
    items = newest_versions(readable_scenes(found, [*cfg.bands, cfg.cloud_band]))
    log.info("%d: %d scenes found, %d free and not repeated", year, len(found), len(items))
    if not items:
        raise RuntimeError(f"No usable scenes for {year}. Try raising imagery.max_cloud.")
    return select_scenes(items, aoi_geom, cfg.scenes_per_tile)
