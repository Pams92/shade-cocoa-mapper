"""Maps and charts."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
from matplotlib.colors import to_rgb
from matplotlib.patches import Patch
from rasterio.enums import Resampling

from .model import CLASS_COLORS
from .samples import COCOA

NO_IMAGERY_COLOR = "#d9d9d9"
MAX_PIXELS = 1400


def _read_small(path: Path, indexes):
    """Read a reduced-size copy of a raster and its map extent."""
    with rasterio.open(path) as src:
        scale = max(src.width, src.height) / MAX_PIXELS
        shape = (
            (max(1, int(src.height / scale)), max(1, int(src.width / scale)))
            if scale > 1
            else (src.height, src.width)
        )
        out_shape = shape if isinstance(indexes, int) else (len(indexes), *shape)
        b = src.bounds
        data = src.read(indexes, out_shape=out_shape, resampling=Resampling.nearest)
        return data, (b.left, b.right, b.bottom, b.top), src.crs


def _save(fig, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def _scale_bar(ax, length_m: float):
    """Draw a scale bar just below the lower left corner of the map."""
    x, _ = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    step = 0.02 * (y1 - y0)
    ax.plot([x, x + length_m], [y0 - step] * 2, color="black", lw=3, solid_capstyle="butt")
    label = f"{length_m / 1000:g} km"
    ax.text(x + length_m / 2, y0 - 1.6 * step, label, ha="center", va="top", fontsize=8)


def plot_samples(aoi, cocoa, other, validation, path: Path, epsg: int = 32635) -> Path:
    """Study area with every reference sample."""
    aoi, cocoa, other, validation = (g.to_crs(epsg) for g in (aoi, cocoa, other, validation))
    fig, ax = plt.subplots(figsize=(8.5, 7))
    aoi.boundary.plot(ax=ax, color="black", lw=1)
    for name, group in other.groupby("class"):
        pts = group.geometry.centroid
        ax.scatter(
            pts.x,
            pts.y,
            s=12,
            color=CLASS_COLORS.get(name, "#888888"),
            lw=0,
            label=f"{name} ({len(group)})",
        )
    pts = cocoa.geometry
    ax.scatter(
        pts.x, pts.y, s=14, color=CLASS_COLORS[COCOA], lw=0, label=f"cocoa, training ({len(cocoa)})"
    )
    pts = validation.geometry.centroid
    ax.scatter(
        pts.x,
        pts.y,
        s=34,
        marker="^",
        facecolor="white",
        edgecolor=CLASS_COLORS[COCOA],
        lw=1.2,
        label=f"cocoa, validation ({len(validation)})",
    )
    ax.set_title("Study area and reference samples", loc="left", fontweight="bold")
    ax.set_aspect("equal")
    ax.set_axis_off()
    _scale_bar(ax, 20_000)
    ax.legend(loc="center left", bbox_to_anchor=(1, 0.5), frameon=False, fontsize=9)
    return _save(fig, path)


def plot_composite(composite: Path, year: int, bands: list[str], path: Path) -> Path:
    """True-colour view; areas without imagery are grey."""
    idx = [bands.index(b) + 1 for b in ("red", "green", "blue")]
    data, extent, _ = _read_small(composite, idx)
    valid = np.isfinite(data).all(axis=0)
    rgb = np.empty((*valid.shape, 3))
    rgb[:] = to_rgb(NO_IMAGERY_COLOR)
    if valid.any():
        low, high = np.percentile(data[:, valid], [1, 98])
        rgb[valid] = np.clip((data[:, valid].T - low) / max(high - low, 1e-6), 0, 1)
    fig, ax = plt.subplots(figsize=(7, 7))
    ax.imshow(rgb, extent=extent)
    ax.set_title(f"Sentinel-2 median composite, {year}", loc="left", fontweight="bold")
    ax.set_axis_off()
    ax.legend(
        handles=[Patch(color=NO_IMAGERY_COLOR, label="no imagery")],
        loc="upper left",
        bbox_to_anchor=(0, 0),
        frameon=False,
        fontsize=9,
    )
    return _save(fig, path)


def plot_class_map(class_map: Path, year: int, codes: dict[str, int], path: Path) -> Path:
    """Land-cover map; areas without imagery are grey."""
    data, extent, _ = _read_small(class_map, 1)
    rgb = np.empty((*data.shape, 3))
    rgb[:] = to_rgb(NO_IMAGERY_COLOR)
    handles = []
    for name, code in codes.items():
        color = CLASS_COLORS.get(name, "#888888")
        rgb[data == code] = to_rgb(color)
        handles.append(Patch(color=color, label=name))
    handles.append(Patch(color=NO_IMAGERY_COLOR, label="no imagery"))
    fig, ax = plt.subplots(figsize=(8.5, 7))
    ax.imshow(rgb, extent=extent, interpolation="nearest")
    ax.set_title(f"Land cover, {year}", loc="left", fontweight="bold")
    ax.set_axis_off()
    ax.legend(
        handles=handles, loc="center left", bbox_to_anchor=(1, 0.5), frameon=False, fontsize=9
    )
    return _save(fig, path)


def plot_accuracy(metrics: pd.DataFrame, path: Path) -> Path:
    """Cocoa precision, recall and F1 under random and spatial splits."""
    years = sorted(metrics["year"].unique())
    names = {"precision_cocoa": "Precision", "recall_cocoa": "Recall", "f1_cocoa": "F1"}
    colors = {"random": "#b9c4cc", "spatial": CLASS_COLORS[COCOA]}
    fig, axes = plt.subplots(
        1, len(years), figsize=(4.2 * len(years) + 1, 3.6), sharey=True, squeeze=False
    )
    for ax, year in zip(axes[0], years, strict=True):
        for k, split in enumerate(("random", "spatial")):
            part = metrics[(metrics["year"] == year) & (metrics["split"] == split)]
            mean, sd = part[list(names)].mean(), part[list(names)].std().fillna(0)
            x = np.arange(len(names)) + (k - 0.5) * 0.36
            ax.bar(
                x,
                mean,
                0.34,
                yerr=sd,
                color=colors[split],
                label=f"{split} split",
                capsize=3,
                error_kw={"lw": 1},
            )
        ax.set_xticks(range(len(names)), list(names.values()))
        ax.set_ylim(0, 1)
        ax.set_title(str(year), loc="left", fontweight="bold")
        ax.spines[["top", "right"]].set_visible(False)
    axes[0, 0].set_ylabel("Cocoa score")
    axes[0, -1].legend(loc="center left", bbox_to_anchor=(1, 0.5), frameon=False)
    return _save(fig, path)
