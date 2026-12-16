"""Train the Random Forest, measure its accuracy and apply it to a composite."""

import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import StratifiedGroupKFold, StratifiedKFold

from .config import ModelConfig
from .features import FEATURE_SETS, ORIGINAL_BANDS, make_features
from .samples import COCOA, reference_points, sample_raster

log = logging.getLogger(__name__)

NO_IMAGERY = 0  # class code for pixels without valid imagery


def new_forest(cfg: ModelConfig, seed: int) -> RandomForestClassifier:
    return RandomForestClassifier(n_estimators=cfg.n_estimators, n_jobs=-1, random_state=seed)


def training_inputs(table: pd.DataFrame, bands: list[str], feature_set: str):
    """Classifier inputs and class names for a training table."""
    pixels = table[bands].to_numpy(dtype="float32")
    return make_features(pixels, bands, feature_set), table["class"].to_numpy()


def cross_validate(
    table: pd.DataFrame,
    bands: list[str],
    cfg: ModelConfig,
    spatial: bool,
    feature_set: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Repeated k-fold validation in which every sample is held out once per repeat.

    With ``spatial=True`` samples in the same block stay together, so the model is
    tested on places it has not seen. A plain random split puts neighbouring
    samples on both sides and usually looks better than the map really is.

    Returns metrics per repeat and a confusion matrix (rows = reference, columns
    = predicted) averaged over repeats.
    """
    X, y = training_inputs(table, bands, feature_set or cfg.features)
    labels = sorted(np.unique(y))
    scheme = "spatial" if spatial else "random"
    metrics, matrices = [], []

    for repeat in range(cfg.repeats):
        seed = cfg.random_state + repeat
        splitter = (StratifiedGroupKFold if spatial else StratifiedKFold)(
            n_splits=cfg.folds, shuffle=True, random_state=seed
        )
        pred = np.empty(len(y), dtype=object)
        for train, test in splitter.split(X, y, groups=table["block"] if spatial else None):
            pred[test] = new_forest(cfg, seed).fit(X[train], y[train]).predict(X[test])
        pred = pred.astype(str)

        _, _, f1, _ = precision_recall_fscore_support(y, pred, labels=labels, zero_division=0)
        p_c, r_c, f_c, _ = precision_recall_fscore_support(
            y == COCOA, pred == COCOA, average="binary", zero_division=0
        )
        metrics.append(
            {
                "split": scheme,
                "repeat": repeat,
                "accuracy_overall": accuracy_score(y, pred),
                "f1_macro": f1.mean(),
                "precision_cocoa": p_c,
                "recall_cocoa": r_c,
                "f1_cocoa": f_c,
            }
        )
        matrices.append(confusion_matrix(y, pred, labels=labels))

    matrix = pd.DataFrame(np.mean(matrices, axis=0), index=labels, columns=labels)
    return pd.DataFrame(metrics), matrix.rename_axis("reference")


def compare_features(table: pd.DataFrame, bands: list[str], cfg: ModelConfig) -> pd.DataFrame:
    """Cocoa scores on unseen blocks for each choice of inputs."""
    choices = {name: (bands, name) for name in FEATURE_SETS}
    if set(ORIGINAL_BANDS) < set(bands):
        choices["four original bands"] = (list(ORIGINAL_BANDS), "bands")
    rows = []
    for name, (used, feature_set) in choices.items():
        metrics, _ = cross_validate(table, used, cfg, spatial=True, feature_set=feature_set)
        scores = metrics[["accuracy_overall", "precision_cocoa", "recall_cocoa", "f1_cocoa"]]
        rows.append({"inputs": name} | scores.mean().to_dict())
    return pd.DataFrame(rows)


def predict_map(
    forest: RandomForestClassifier,
    composite: Path,
    codes: dict[str, int],
    out_path: Path,
    bands: list[str],
    feature_set: str,
) -> Path:
    """Classify a composite. Pixels without valid imagery are written as 0."""
    to_code = np.array([codes[c] for c in forest.classes_], dtype="uint8")
    with rasterio.open(composite) as src:
        profile = src.profile | {
            "count": 1,
            "dtype": "uint8",
            "nodata": NO_IMAGERY,
            "compress": "deflate",
        }
        with rasterio.open(out_path, "w", **profile) as dst:
            dst.write_colormap(1, colormap(codes))
            for row in range(0, src.height, 256):
                window = rasterio.windows.Window(0, row, src.width, min(256, src.height - row))
                pixels = src.read(window=window)
                valid = np.isfinite(pixels).all(axis=0)
                out = np.full(valid.shape, NO_IMAGERY, dtype="uint8")
                if valid.any():
                    proba = forest.predict_proba(
                        make_features(pixels[:, valid].T, bands, feature_set)
                    )
                    out[valid] = to_code[proba.argmax(axis=1)]
                dst.write(out, 1, window=window)
    return out_path


CLASS_COLORS = {
    "agriculture": "#e0b83e",
    "cocoa": "#8c3b1e",
    "primary forest": "#14532d",
    "savanna": "#d6cf9a",
    "secondary forest": "#6aa84f",
    "urban": "#7a5c99",
    "water": "#2f7fb8",
}


def colormap(codes: dict[str, int]) -> dict[int, tuple[int, int, int, int]]:
    table = {NO_IMAGERY: (0, 0, 0, 0)}
    for name, code in codes.items():
        h = CLASS_COLORS.get(name, "#888888").lstrip("#")
        table[code] = (*(int(h[i : i + 2], 16) for i in (0, 2, 4)), 255)
    return table


def validate_with_polygons(
    class_map: Path, cocoa: gpd.GeoDataFrame, codes: dict[str, int], other=None
) -> dict:
    """Check the map at independent reference polygons.

    Polygons without imagery are counted but not scored. Cocoa polygons alone
    only give recall; precision needs non-cocoa reference polygons as well.
    """

    with rasterio.open(class_map) as src:
        map_crs = src.crs

    def read(gdf):
        values = sample_raster(class_map, reference_points(gdf.to_crs(map_crs)))[:, 0]
        return values[values != NO_IMAGERY], int((values == NO_IMAGERY).sum())

    values, missing = read(cocoa)
    hits = int((values == codes[COCOA]).sum())
    result = {
        "cocoa_polygons": len(cocoa),
        "cocoa_without_imagery": missing,
        "cocoa_detected": hits,
        "recall_cocoa": hits / len(values) if len(values) else np.nan,
    }
    if other is not None:
        values, missing = read(other)
        false_hits = int((values == codes[COCOA]).sum())
        result |= {
            "other_polygons": len(other),
            "other_without_imagery": missing,
            "other_mapped_as_cocoa": false_hits,
            "precision_cocoa": hits / (hits + false_hits) if hits + false_hits else np.nan,
        }
    return result


def class_areas(class_map: Path, codes: dict[str, int]) -> pd.DataFrame:
    """Mapped area per class in hectares, including the area without imagery."""
    names = {NO_IMAGERY: "no imagery"} | {v: k for k, v in codes.items()}
    counts = np.zeros(256, dtype="int64")
    with rasterio.open(class_map) as src:
        pixel_ha = abs(src.transform.a * src.transform.e) / 10_000
        for _, window in src.block_windows(1):
            counts += np.bincount(src.read(1, window=window).ravel(), minlength=256)
    return pd.DataFrame(
        {"class": list(names.values()), "area_ha": [counts[c] * pixel_ha for c in names]}
    )
