"""Turn reference points and polygons into a training table."""

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio

COCOA = "cocoa"


def reference_points(gdf: gpd.GeoDataFrame) -> gpd.GeoSeries:
    """One point per feature: the centroid, or an inside point if it falls outside."""
    centroid = gdf.geometry.centroid
    inside = centroid.within(gdf.geometry) | (gdf.geom_type == "Point")
    return centroid.where(inside, gdf.geometry.representative_point())


def sample_raster(path: Path, points: gpd.GeoSeries) -> np.ndarray:
    """Raster values at each point, one row per point and one column per band."""
    with rasterio.open(path) as src:
        pts = points.to_crs(src.crs)
        return np.array(list(src.sample(zip(pts.x, pts.y, strict=True))))


def training_table(
    composite: Path,
    cocoa: gpd.GeoDataFrame,
    other: gpd.GeoDataFrame,
    year: int,
    bands: list[str],
    block_size_m: float,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Build the training samples for one year.

    Samples without valid imagery are dropped, as are repeated samples of one
    class in one pixel: copies on both sides of a split would inflate accuracy.
    """
    with rasterio.open(composite) as src:
        crs, transform = src.crs, src.transform

    frames = []
    for gdf in (cocoa[cocoa["year"] == year], other):
        gdf = gdf.to_crs(crs)
        pts = reference_points(gdf)
        frame = pd.DataFrame(sample_raster(composite, pts), columns=bands)
        frame["class"] = gdf["class"].to_numpy()
        frame["x"], frame["y"] = pts.x.to_numpy(), pts.y.to_numpy()
        frames.append(frame)
    table = pd.concat(frames, ignore_index=True)

    total = len(table)
    table = table[np.isfinite(table[bands]).all(axis=1)]
    with_imagery = len(table)

    rows, cols = rasterio.transform.rowcol(transform, table["x"], table["y"])
    pixel = pd.DataFrame({"r": rows, "c": cols, "class": table["class"].to_numpy()})
    table = table[~pixel.duplicated().to_numpy()].reset_index(drop=True)

    table["block"] = (
        (table["x"] // block_size_m).astype(int).astype(str)
        + "_"
        + (table["y"] // block_size_m).astype(int).astype(str)
    )
    counts = {
        "samples_total": total,
        "samples_without_imagery": total - with_imagery,
        "samples_duplicate": with_imagery - len(table),
        "samples_used": len(table),
    }
    return table, counts
