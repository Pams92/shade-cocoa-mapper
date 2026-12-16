import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from shapely.geometry import box

from cocoa_mapper.config import load_config
from cocoa_mapper.demo import make_demo
from cocoa_mapper.features import make_features
from cocoa_mapper.model import NO_IMAGERY, validate_with_polygons
from cocoa_mapper.pipeline import composite_path, read_inputs, run
from cocoa_mapper.samples import training_table


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    cfg = make_demo(tmp_path_factory.mktemp("demo"))
    return cfg, run(cfg)


def test_pixels_without_imagery_are_never_classified(demo):
    cfg, summary = demo
    with rasterio.open(cfg.output_dir / "rasters" / "landcover_2018.tif") as src:
        data = src.read(1)
    assert (data[:, -20:] == NO_IMAGERY).all()
    assert (data[:, :-20] != NO_IMAGERY).all()
    assert summary["coverage"].iloc[0] == pytest.approx(0.9, abs=0.01)


def test_map_matches_the_made_up_scene(demo):
    _, summary = demo
    assert summary["recall_cocoa"].iloc[0] > 0.9
    assert summary["f1_cocoa_spatial"].iloc[0] > 0.8


def test_outputs_are_written(demo):
    cfg, _ = demo
    names = {p.name for p in cfg.output_dir.rglob("*") if p.is_file()}
    assert {
        "summary.csv",
        "cross_validation.csv",
        "confusion_2018_spatial.csv",
        "mapped_area.csv",
        "class_codes.json",
        "feature_comparison.csv",
        "landcover_2018.png",
        "composite_2018.png",
        "accuracy.png",
        "samples.png",
        "run.json",
    } <= names
    area = pd.read_csv(cfg.output_dir / "tables" / "mapped_area.csv")
    assert area["area_ha"].sum() == pytest.approx(200 * 200 * 1)  # 100 m pixels = 1 ha


def test_repeated_samples_and_gaps_are_dropped(demo):
    cfg, _ = demo
    layers = read_inputs(cfg)
    cocoa = layers["training_cocoa"]
    doubled = pd.concat([cocoa, cocoa], ignore_index=True)
    args = (layers["training_other"], 2018, cfg.imagery.bands, 2500)
    once, _ = training_table(composite_path(cfg, 2018), cocoa, *args)
    table, counts = training_table(composite_path(cfg, 2018), doubled, *args)
    assert len(table) == len(once)
    assert counts["samples_duplicate"] >= len(cocoa)
    assert counts["samples_without_imagery"] > 0
    assert np.isfinite(table[cfg.imagery.bands]).all().all()


def test_validation_skips_gaps_and_does_not_depend_on_class_codes(tmp_path):
    path = tmp_path / "map.tif"
    data = np.array([[3, 3, 1, 0]], dtype="uint8")
    transform = rasterio.transform.from_origin(0, 10, 10, 10)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=1,
        width=4,
        count=1,
        dtype="uint8",
        crs=32635,
        transform=transform,
        nodata=0,
    ) as dst:
        dst.write(data, 1)
    cells = gpd.GeoDataFrame(
        geometry=[box(10 * i, 0, 10 * i + 10, 10) for i in range(4)], crs=32635
    )
    codes = {"cocoa": 3, "water": 1}
    result = validate_with_polygons(path, cells, codes)
    assert result["cocoa_without_imagery"] == 1
    assert result["recall_cocoa"] == pytest.approx(2 / 3)
    assert "precision_cocoa" not in result
    result = validate_with_polygons(path, cells.iloc[[0]], codes, other=cells.iloc[[1, 2]])
    assert result["precision_cocoa"] == pytest.approx(0.5)


def test_misspelled_setting_is_rejected(demo, tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("data: {aoi: a}\nyears: [2018]\nmax_clouds: 3\n")
    with pytest.raises(ValueError, match="max_clouds"):
        load_config(path)


def test_reference_data_is_kept_out_of_the_repository(request):
    root = request.config.rootpath
    rules = (root / ".gitignore").read_text().splitlines()
    assert {"/data/*", "!/data/README.md", "!/data/aoi.geojson"} <= set(rules)


def test_missing_reference_data_is_explained(tmp_path):
    cfg = make_demo(tmp_path)
    cfg.data.training_cocoa.unlink()
    with pytest.raises(SystemExit, match="shared on request"):
        read_inputs(cfg)


def test_indices_ignore_overall_brightness():
    bands = ["nir", "red"]
    pixels = np.array([[3000, 300], [1500, 150], [0, 0]], dtype="float32")
    result = make_features(pixels, bands, "indices")[:, 0]
    assert result[0] == pytest.approx(result[1])
    assert result[2] == 0
    assert make_features(pixels, bands, "bands+indices").shape == (3, 3)
    with pytest.raises(ValueError, match="model.features"):
        make_features(pixels, bands, "everything")
