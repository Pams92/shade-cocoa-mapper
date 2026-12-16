from datetime import datetime
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
import pystac
import pytest
import rasterio
from shapely.geometry import box, mapping

from cocoa_mapper import composite
from cocoa_mapper.composite import Grid, coverage_fraction, is_current, median
from cocoa_mapper.config import ImageryConfig
from cocoa_mapper.harmonise import scene_gains
from cocoa_mapper.imagery import newest_versions, readable_scenes, select_scenes


def scene(name, tile, cloud, geom):
    return SimpleNamespace(
        id=name, geometry=mapping(geom), properties={"grid:code": tile, "eo:cloud_cover": cloud}
    )


def listed(name, baseline, href="https://x/a.tif"):
    return SimpleNamespace(
        id=name,
        properties={"s2:processing_baseline": baseline},
        assets={"scl": SimpleNamespace(href=href)},
    )


def test_paid_files_and_old_versions_are_left_out():
    items = [
        listed("S2B_35NPA_20180121_0_L2A", "00.01"),
        listed("S2B_35NPA_20180121_1_L2A", "05.00", "s3://sentinel-s2-l2a/SCL.jp2"),
        listed("S2B_35NQA_20180309_0_L2A", "00.01"),
        listed("S2B_35NQA_20180309_1_L2A", "05.00"),
        listed("S2A_35NQA_20180314_0_L2A", "02.07"),
        listed("S2A_35NQA_20180314_1_L2A", "02.07"),  # second piece of the same pass
    ]
    kept = newest_versions(readable_scenes(items, ["scl"]))
    assert [i.id for i in kept] == [items[k].id for k in (0, 3, 4, 5)]


def test_every_tile_gets_scenes_even_when_another_tile_is_clearer():
    west, east = box(0, 0, 1, 1), box(1, 0, 2, 1)
    items = [scene(f"w{i}", "W", i, west) for i in range(10)]
    items += [scene(f"e{i}", "E", 30 + i, east) for i in range(3)]
    chosen = select_scenes(items, box(0, 0, 2, 1), scenes_per_tile=2)
    assert {i.id for i in chosen} == {"w0", "w1", "e0", "e1"}


def test_partial_passes_are_combined_before_adding_clear_repeats():
    left, right = box(0, 0, 0.6, 1), box(0.5, 0, 1, 1)
    items = [scene("l0", "T", 1, left), scene("l1", "T", 2, left), scene("r0", "T", 35, right)]
    chosen = select_scenes(items, box(0, 0, 1, 1), scenes_per_tile=2)
    assert {i.id for i in chosen} == {"l0", "r0"}


def test_median_ignores_gaps():
    nan = np.nan
    layers = [np.array([[v]], dtype="float32") for v in ([1, 5, nan], [3, nan, nan], [8, 7, nan])]
    assert np.array_equal(median(layers)[0, 0], [3, 6, nan], equal_nan=True)


def test_blocks_cover_the_grid_once():
    grid = Grid(300_000, 100_000, 20, 2500, 1100, 32635)
    count = np.zeros((grid.height, grid.width), dtype=int)
    for window, part in grid.blocks():
        count[window.toslices()] += 1
        assert part.left == grid.left + window.col_off * 20
        assert part.top == grid.top - window.row_off * 20
    assert (count == 1).all()


@pytest.fixture
def archive(tmp_path, monkeypatch):
    """Two overlapping half-scenes saved as real GeoTIFFs, and a catalogue that lists them."""
    cfg = ImageryConfig(bands=["blue", "green", "red", "nir"], resolution=100)
    x0, y0, n = 300_000, 100_000, 60
    aoi = gpd.GeoDataFrame(geometry=[box(x0, y0 - n * 100, x0 + n * 100, y0)], crs=cfg.epsg)
    footprint = aoi.to_crs(4326)

    def item(name, cols, value, baseline):
        scene = pystac.Item(
            name,
            mapping(footprint.geometry[0]),
            list(footprint.total_bounds),
            datetime(2018, 1, 1),
            {"s2:processing_baseline": baseline},
        )
        for band in [*cfg.bands, cfg.cloud_band]:
            data = np.zeros((n, n), dtype="uint16")
            data[:, cols] = 4 if band == cfg.cloud_band else value
            if band == cfg.cloud_band:
                data[:10, 20:30] = 9  # a cloud where the two scenes overlap
            path = tmp_path / f"{name}_{band}.tif"
            profile = {"driver": "GTiff", "height": n, "width": n, "count": 1, "dtype": "uint16"}
            transform = rasterio.transform.from_origin(x0, y0, 100, 100)
            with rasterio.open(path, "w", crs=cfg.epsg, transform=transform, **profile) as dst:
                dst.write(data, 1)
            scene.add_asset(band, pystac.Asset(str(path)))
        return scene

    items = [item("a", slice(0, 30), 500, "02.07"), item("b", slice(20, 45), 1700, "05.00")]
    monkeypatch.setattr(composite, "search_scenes", lambda *args: items)
    monkeypatch.setattr(composite, "BLOCK", 25)
    monkeypatch.setattr(Grid.blocks, "__defaults__", (25,))
    return SimpleNamespace(aoi=aoi, cfg=cfg, items=items, out=tmp_path / "out" / "comp.tif")


def columns(path, band):
    with rasterio.open(path) as src:
        return src.read(band)


def test_scenes_become_a_composite_with_gaps_marked(archive):
    archive.cfg.match_brightness = False
    path = composite.build_composite(archive.aoi, 2018, archive.cfg, archive.out)
    red = columns(path, 3)
    assert (red[10:, :20] == 500).all()
    assert (red[10:, 20:30] == 600).all()  # mean of 500 and 1700 - 1000
    assert (red[:, 30:45] == 700).all()
    assert np.isnan(red[:, 45:]).all() and np.isnan(red[:10, 20:30]).all()
    assert coverage_fraction(path, archive.aoi) == pytest.approx((45 * 60 - 100) / 3600, abs=0.01)
    assert is_current(path, archive.cfg) and not is_current(path, ImageryConfig())
    assert [p.name for p in path.parent.iterdir()] == ["comp.tif"]  # temporary files are gone


def test_brightness_is_matched_in_the_composite(archive, monkeypatch):
    monkeypatch.setattr(composite, "MATCHING_RESOLUTION", 100)
    red = columns(composite.build_composite(archive.aoi, 2018, archive.cfg, archive.out), 3)
    assert red[30, 5] == pytest.approx(red[30, 40], rel=0.01)


def test_an_interrupted_run_continues(archive, monkeypatch):
    real, calls = composite.median, []

    def stop_after_three(layers):
        calls.append(1)
        if len(calls) == 4:
            raise KeyboardInterrupt
        return real(layers)

    monkeypatch.setattr(composite, "median", stop_after_three)
    with pytest.raises(KeyboardInterrupt):
        composite.build_composite(archive.aoi, 2018, archive.cfg, archive.out)
    assert not archive.out.exists()
    calls.clear()
    monkeypatch.setattr(composite, "median", lambda layers: calls.append(1) or real(layers))
    resumed = columns(composite.build_composite(archive.aoi, 2018, archive.cfg, archive.out), 3)
    again = archive.out.with_name("again.tif")
    total = len(Grid.covering(archive.aoi, 100, archive.cfg.epsg).blocks())
    assert len(calls) <= total - 3
    whole = columns(composite.build_composite(archive.aoi, 2018, archive.cfg, again), 3)
    assert np.array_equal(resumed, whole, equal_nan=True)


def test_a_scene_with_a_missing_file_is_left_out_in_every_band(archive):
    archive.cfg.match_brightness = False
    archive.items[1].assets["nir"].href = "/missing.tif"
    path = composite.build_composite(archive.aoi, 2018, archive.cfg, archive.out)
    assert (columns(path, 1)[30, 20:30] == 500).all()
    assert np.isnan(columns(path, 1)[30, 30:45]).all()


def test_no_connection_stops_the_run(archive):
    for item in archive.items:
        item.assets["scl"].href = "/missing.tif"
    with pytest.raises(RuntimeError, match="run the same command again"):
        composite.build_composite(archive.aoi, 2018, archive.cfg, archive.out)


def test_failed_downloads_are_repeated(archive, monkeypatch):
    real, links = rasterio.open, []

    def unreliable(href, *args, **kwargs):
        links.append(href)
        if len(links) < 3:
            raise rasterio.errors.RasterioIOError("connection lost")
        return real(archive.items[0].assets["red"].href)

    monkeypatch.setattr(composite.rasterio, "open", unreliable)
    monkeypatch.setattr(composite.time, "sleep", lambda s: None)
    data = composite.read_file("https://x/a.tif", Grid.covering(archive.aoi, 100, 32635))
    assert (data[:60, :30] == 500).all()
    assert links == ["https://x/a.tif", "https://x/a.tif?attempt=1", "https://x/a.tif?attempt=2"]


def test_brightness_matching_removes_the_edge_between_passes():
    """Two passes that share a narrow strip: one is 40% brighter. Land cover also differs."""
    rng = np.random.default_rng(0)
    truth = np.full((60, 100), 400.0)
    truth[:, 70:] = 900  # a real difference, which must survive
    stack = np.full((4, 2, 60, 100), np.nan)
    true_gain = [1.0, 1.1, 1.4, 1.5]
    for k, cols in enumerate([slice(0, 55), slice(0, 55), slice(45, 100), slice(45, 100)]):
        noise = rng.normal(1, 0.05, (2, 60, 100))
        stack[k, :, :, cols] = (truth * true_gain[k] * noise)[:, :, cols]
    gains = scene_gains(stack)
    corrected = gains * np.array(true_gain)[:, None]
    assert np.ptp(corrected, axis=0).max() < 0.03 * corrected.mean()
    fixed = np.nanmedian(stack * gains[:, :, None, None], axis=0)
    assert fixed[:, :, 80:].mean() / fixed[:, :, 10:60].mean() == pytest.approx(2.25, rel=0.05)


def test_scenes_without_overlap_are_left_alone():
    stack = np.full((2, 1, 20, 40), np.nan)
    stack[0, :, :, :20], stack[1, :, :, 20:] = 100, 300
    assert (scene_gains(stack) == 1).all()
