"""Small made-up dataset for trying the workflow without downloading imagery."""

from pathlib import Path

import geopandas as gpd
import numpy as np
import yaml
from rasterio.windows import Window
from shapely.geometry import Point, box

from .composite import Grid, write_composite
from .config import Config, load_config
from .pipeline import composite_path

# Invented reflectances in the order of config.ALL_BANDS, not measurements.
SPECTRA = {
    "cocoa": (300, 560, 380, 900, 2500, 3100, 3300, 3400, 1700, 800),
    "primary forest": (220, 400, 240, 650, 2000, 2500, 2700, 2800, 1300, 550),
    "savanna": (700, 1000, 1300, 1700, 2200, 2400, 2500, 2700, 3000, 2000),
    "water": (600, 500, 350, 300, 250, 220, 200, 180, 90, 60),
}
EPSG, X0, Y0, SIZE, RES = 32635, 300_000, 100_000, 200, 100


def make_demo(folder: Path, seed: int = 0) -> Config:
    """Write invented samples and composites to ``folder`` and return a config.

    The scene is four class quadrants with noise. Its right edge has no imagery.
    """
    rng = np.random.default_rng(seed)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    names, half, extent = list(SPECTRA), SIZE // 2, SIZE * RES

    truth = np.zeros((SIZE, SIZE), dtype=int)
    truth[:half, half:], truth[half:, :half], truth[half:, half:] = 1, 2, 3

    def points(label: int, n: int) -> list[Point]:
        rows, cols = np.nonzero(truth == label)
        pick = rng.choice(len(rows), n, replace=False)
        return [
            Point(X0 + (c + 0.5) * RES, Y0 - (r + 0.5) * RES)
            for r, c in zip(rows[pick], cols[pick], strict=True)
        ]

    def save(geometry, name, **columns):
        gdf = gpd.GeoDataFrame(geometry=geometry, crs=EPSG).assign(**columns)
        gdf.to_crs(4326).to_file(folder / f"{name}.geojson", driver="GeoJSON")

    save([box(X0, Y0 - extent, X0 + extent, Y0)], "aoi")
    save(points(0, 80), "training_cocoa", **{"class": "cocoa", "year": 2018})
    other = [(p.buffer(150), names[k]) for k in (1, 2, 3) for p in points(k, 60)]
    save([g for g, _ in other], "training_other", **{"class": [c for _, c in other]})
    save([p.buffer(150) for p in points(0, 20)], "validation_cocoa", **{"class": "cocoa"})

    config = {
        "data": {
            k: f"{k}.geojson"
            for k in ("aoi", "training_cocoa", "training_other", "validation_cocoa")
        },
        "output_dir": "outputs",
        "years": [2018],
        "imagery": {"resolution": RES},
        "model": {"n_estimators": 50, "repeats": 2, "block_size_m": 2500},
    }
    (folder / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    cfg = load_config(folder / "config.yaml")

    spectra = np.array(list(SPECTRA.values()), dtype="float32")
    data = np.moveaxis(spectra[truth], -1, 0) * rng.normal(
        1, 0.15, (len(cfg.imagery.bands), SIZE, SIZE)
    )
    data[:, :, -20:] = np.nan
    grid = Grid(X0, Y0, RES, SIZE, SIZE, EPSG)
    whole = Window(0, 0, SIZE, SIZE)
    write_composite([(whole, data)], grid, composite_path(cfg, 2018), cfg.imagery)
    return cfg
