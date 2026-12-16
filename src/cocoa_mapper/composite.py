"""Build annual median composites, one block of the map at a time.

Only the scenes that cover a block are read, and each finished block is saved
to disk. Memory use therefore stays small, and an interrupted run continues
where it stopped.
"""

import hashlib
import json
import logging
import math
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
import rasterio.features
from rasterio.enums import Resampling
from rasterio.errors import RasterioIOError
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window, from_bounds
from shapely.geometry import box, shape

from .config import ImageryConfig
from .harmonise import scene_gains
from .imagery import boa_offset, search_scenes

log = logging.getLogger(__name__)

BLOCK = 1024  # pixels
ATTEMPTS = 5  # tries per file before giving up
MATCHING_RESOLUTION = 500  # metres; coarse pixels are enough to compare brightness
GDAL_SETTINGS = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_HTTP_MULTIPLEX": "YES",
    "GDAL_HTTP_CONNECTTIMEOUT": "20",
    "GDAL_HTTP_TIMEOUT": "120",
    "GDAL_HTTP_MAX_RETRY": "3",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "CPL_VSIL_CURL_CACHE_SIZE": 256 * 1024 * 1024,
}


@dataclass(frozen=True)
class Grid:
    """Output pixels: upper left corner, pixel size, shape and coordinate system."""

    left: float
    top: float
    resolution: float
    height: int
    width: int
    epsg: int

    @classmethod
    def covering(cls, aoi: gpd.GeoDataFrame, resolution: float, epsg: int) -> "Grid":
        """Grid over the study area, aligned to whole multiples of the pixel size."""
        west, south, east, north = aoi.to_crs(epsg).total_bounds
        left = math.floor(west / resolution) * resolution
        top = math.ceil(north / resolution) * resolution
        height = math.ceil((top - south) / resolution)
        width = math.ceil((east - left) / resolution)
        return cls(left, top, resolution, height, width, epsg)

    def blocks(self, size: int = BLOCK) -> list[tuple[Window, "Grid"]]:
        """Split into blocks. Each comes with its position and its own small grid."""
        result = []
        for row in range(0, self.height, size):
            for col in range(0, self.width, size):
                height, width = min(size, self.height - row), min(size, self.width - col)
                left = self.left + col * self.resolution
                top = self.top - row * self.resolution
                part = Grid(left, top, self.resolution, height, width, self.epsg)
                result.append((Window(col, row, width, height), part))
        return result

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        right = self.left + self.width * self.resolution
        return self.left, self.top - self.height * self.resolution, right, self.top

    @property
    def transform(self):
        return from_origin(self.left, self.top, self.resolution, self.resolution)


class UnreadableFile(Exception):
    """A file that still fails after several attempts."""


def read_file(href: str, grid: Grid) -> np.ndarray:
    """Read one band on the grid. Pixels outside the file are 0, the nodata value.

    Failed downloads are repeated. GDAL remembers a failed address, so each new
    attempt adds a harmless query to the link to make it look like a new one.
    """
    for attempt in range(ATTEMPTS):
        retry = f"?attempt={attempt}" if attempt and href.startswith("http") else ""
        try:
            with rasterio.open(href + retry) as src:
                if src.crs.to_epsg() == grid.epsg:
                    return _read_aligned(src, grid)
                with WarpedVRT(src, crs=f"EPSG:{grid.epsg}", nodata=0) as vrt:
                    return _read_aligned(vrt, grid)
        except RasterioIOError as error:
            problem = error
            if not href.startswith("http"):
                break
            if attempt < ATTEMPTS - 1:
                time.sleep(2**attempt)
    raise UnreadableFile(f"{href}: {problem}")


def _read_aligned(src, grid: Grid) -> np.ndarray:
    out = np.zeros((grid.height, grid.width), dtype="float32")
    left, bottom, right, top = src.bounds
    res = grid.resolution
    # Output pixels whose centre lies inside the file.
    col0 = max(0, math.ceil((left - grid.left) / res - 0.5))
    col1 = min(grid.width, math.ceil((right - grid.left) / res - 0.5))
    row0 = max(0, math.ceil((grid.top - top) / res - 0.5))
    row1 = min(grid.height, math.ceil((grid.top - bottom) / res - 0.5))
    if col0 >= col1 or row0 >= row1:
        return out
    west, north = grid.left + col0 * res, grid.top - row0 * res
    east, south = grid.left + col1 * res, grid.top - row1 * res
    # Trim to the file. This moves the edge by less than one output pixel.
    window = from_bounds(
        max(west, left), max(south, bottom), min(east, right), min(north, top), src.transform
    )
    out[row0:row1, col0:col1] = src.read(
        1, window=window, out_shape=(row1 - row0, col1 - col0), resampling=Resampling.nearest
    )
    return out


def read_scene(item, grid: Grid, cfg: ImageryConfig, pool: ThreadPoolExecutor):
    """Cloud-free reflectance of shape (band, y, x), or None if nothing is clear."""
    scl = read_file(item.assets[cfg.cloud_band].href, grid)
    clear = np.isin(scl, cfg.clear_scl_codes)
    if not clear.any():
        return None
    hrefs = [item.assets[b].href for b in cfg.bands]
    data = np.stack(list(pool.map(partial(read_file, grid=grid), hrefs)))
    data[:, ~clear | (data == 0).any(axis=0)] = np.nan
    offset = boa_offset(item)
    return np.maximum(data - offset, 0) if offset else data


def read_scenes(items, grid: Grid, cfg: ImageryConfig, scene_pool, file_pool) -> list:
    """Read the scenes that touch the grid, as (position in items, data) pairs.

    A scene with an unreadable file is left out completely for this block, so
    that all bands of a pixel always come from the same scenes.
    """
    area = box(*grid.bounds)
    footprints = gpd.GeoSeries([shape(i.geometry) for i in items], crs=4326).to_crs(grid.epsg)
    near = [k for k, g in enumerate(footprints) if g.intersects(area)]

    def read(k):
        try:
            return k, read_scene(items[k], grid, cfg, file_pool)
        except UnreadableFile as error:
            log.warning("\n  skipped one scene in one block: %s", error)
            return k, error

    results = list(scene_pool.map(read, near))
    failed = [r for _, r in results if isinstance(r, UnreadableFile)]
    if len(failed) > len(near) / 2:
        raise RuntimeError(
            "More than half of the scenes could not be read. Check the internet connection, then "
            f"run the same command again to continue. Last problem: {failed[-1]}"
        )
    return [(k, r) for k, r in results if isinstance(r, np.ndarray)]


def median(layers: list[np.ndarray]) -> np.ndarray:
    """Median over scenes that ignores NaN, for arrays of shape (band, y, x)."""
    bands = []
    for b in range(len(layers[0])):
        values = np.sort(np.stack([layer[b] for layer in layers]), axis=0)  # NaN goes last
        count = np.isfinite(values).sum(axis=0)
        low = np.take_along_axis(values, np.maximum(count - 1, 0)[None] // 2, axis=0)[0]
        high = np.take_along_axis(values, np.minimum(count // 2, len(values) - 1)[None], axis=0)[0]
        bands.append(np.where(count > 0, (low + high) / 2, np.nan))
    return np.stack(bands).astype("float32")


def match_scenes(items, aoi, cfg: ImageryConfig, scene_pool, file_pool) -> np.ndarray:
    """Brightness multipliers of shape (scene, band), from a coarse copy of the scenes."""
    grid = Grid.covering(aoi, max(MATCHING_RESOLUTION, cfg.resolution), cfg.epsg)
    stack = np.full((len(items), len(cfg.bands), grid.height, grid.width), np.nan, "float32")
    for k, data in read_scenes(items, grid, cfg, scene_pool, file_pool):
        stack[k] = data
    return scene_gains(stack)


def settings_tag(cfg: ImageryConfig) -> str:
    return json.dumps(vars(cfg), sort_keys=True)


def is_current(path: Path, cfg: ImageryConfig) -> bool:
    """True if the composite exists and was made with the same imagery settings."""
    if not path.exists():
        return False
    with rasterio.open(path) as src:
        return src.tags().get("settings") == settings_tag(cfg)


def write_composite(blocks, grid: Grid, path: Path, cfg: ImageryConfig) -> Path:
    """Save (window, data) blocks as one tiled GeoTIFF with NaN as nodata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial_path = path.with_name(f"{path.stem}.partial.tif")
    with rasterio.open(
        partial_path,
        "w",
        driver="GTiff",
        height=grid.height,
        width=grid.width,
        count=len(cfg.bands),
        dtype="float32",
        crs=f"EPSG:{grid.epsg}",
        transform=grid.transform,
        nodata=np.nan,
        tiled=True,
        compress="deflate",
        interleave="band",
        BIGTIFF="IF_SAFER",
    ) as dst:
        for window, data in blocks:
            dst.write(data.astype("float32"), window=window)
        dst.descriptions = tuple(cfg.bands)
        dst.update_tags(settings=settings_tag(cfg))
    partial_path.replace(path)
    return path


def show_progress(done: int, total: int, skipped: int, started: float) -> None:
    minutes = (time.time() - started) / 60
    new = done - skipped
    left = f", about {minutes / new * (total - done):.0f} min left" if new else ""
    bar = "#" * (30 * done // total)
    sys.stdout.write(f"\r  [{bar:<30}] {done} of {total} blocks, {minutes:.0f} min{left}      ")
    sys.stdout.write("\n" if done == total else "")
    sys.stdout.flush()


def build_composite(
    aoi: gpd.GeoDataFrame, year: int, cfg: ImageryConfig, path: Path, threads: int = 32
) -> Path:
    """Search, read, mask, match and save the composite for one year."""
    items = search_scenes(aoi, year, cfg)
    grid = Grid.covering(aoi, cfg.resolution, cfg.epsg)

    # Blocks are kept under a name that changes with the settings and the scenes.
    key = settings_tag(cfg) + json.dumps([grid.bounds, [i.id for i in items]])
    parts = path.with_name(f"{path.stem}.blocks-{hashlib.sha256(key.encode()).hexdigest()[:10]}")
    parts.mkdir(parents=True, exist_ok=True)

    with (
        rasterio.Env(**GDAL_SETTINGS),
        ThreadPoolExecutor(8, initializer=_gdal_thread) as scene_pool,
        ThreadPoolExecutor(threads, initializer=_gdal_thread) as file_pool,
    ):
        gains_file = parts / "gains.npy"
        if gains_file.exists():
            gains = np.load(gains_file)
        else:
            gains = np.ones((len(items), len(cfg.bands)))
            if cfg.match_brightness:
                gains = match_scenes(items, aoi, cfg, scene_pool, file_pool)
            _save(gains_file, gains)

        blocks = grid.blocks()
        files = [parts / f"{w.row_off}_{w.col_off}.npy" for w, _ in blocks]
        done = skipped = sum(f.exists() for f in files)
        if skipped:
            log.info("  continuing: %d of %d blocks were already finished", skipped, len(blocks))
        started = time.time()
        for (_, part), file in zip(blocks, files, strict=True):
            if file.exists():
                continue
            layers = [
                data * gains[k][:, None, None].astype("float32")
                for k, data in read_scenes(items, part, cfg, scene_pool, file_pool)
            ]
            empty = np.full((len(cfg.bands), part.height, part.width), np.nan, "float32")
            _save(file, median(layers) if layers else empty)
            done += 1
            show_progress(done, len(blocks), skipped, started)

    data = ((w, np.load(f)) for (w, _), f in zip(blocks, files, strict=True))
    write_composite(data, grid, path, cfg)
    shutil.rmtree(parts, ignore_errors=True)
    return path


def _gdal_thread() -> None:
    """GDAL settings are separate for each thread."""
    rasterio.Env(**GDAL_SETTINGS).__enter__()


def _save(path: Path, array: np.ndarray) -> None:
    """Write to a temporary name first, so a stopped run leaves no half-written file."""
    temporary = path.with_suffix(".tmp")
    with open(temporary, "wb") as f:
        np.save(f, array)
    temporary.replace(path)


def coverage_fraction(path: Path, aoi: gpd.GeoDataFrame) -> float:
    """Share of the study area that has valid imagery in every band."""
    valid = total = 0
    with rasterio.open(path) as src:
        geom = aoi.to_crs(src.crs).union_all()
        for _, window in src.block_windows(1):
            if not geom.intersects(box(*src.window_bounds(window))):
                continue
            ok = np.isfinite(src.read(window=window)).all(axis=0)
            inside = rasterio.features.geometry_mask(
                [geom], ok.shape, src.window_transform(window), invert=True
            )
            valid += int((ok & inside).sum())
            total += int(inside.sum())
    return valid / total if total else 0.0
