"""Run the whole workflow."""

import json
import logging
from pathlib import Path

import geopandas as gpd
import pandas as pd

from . import __version__, composite, figures, model
from .config import Config
from .samples import COCOA, training_table

log = logging.getLogger(__name__)


def read_inputs(cfg: Config) -> dict[str, gpd.GeoDataFrame | None]:
    """Read the vector layers and check that they can be used."""
    layers = {}
    for name in ("aoi", "training_cocoa", "training_other", "validation_cocoa", "validation_other"):
        path = getattr(cfg.data, name)
        if path and not path.exists():
            raise SystemExit(
                f"Missing file: {path}\nThe reference samples are shared on request. See "
                "data/README.md for how to get them or use your own. To try the workflow "
                "without them, run: cocoa-mapper demo"
            )
        layers[name] = gpd.read_file(path) if path else None
    for name, columns in {"training_cocoa": {"class", "year"}, "training_other": {"class"}}.items():
        missing = columns - set(layers[name].columns)
        if missing:
            raise ValueError(f"{name} needs the column(s): {', '.join(sorted(missing))}")
    if set(layers["training_cocoa"]["class"]) != {COCOA}:
        raise ValueError(f"training_cocoa may only contain the class '{COCOA}'")
    for year in cfg.years:
        if not (layers["training_cocoa"]["year"] == year).any():
            raise ValueError(f"training_cocoa has no points for {year}")
    return layers


def composite_path(cfg: Config, year: int) -> Path:
    """Composite file name. It includes the resolution so trial runs are not reused."""
    return cfg.output_dir / "rasters" / f"composite_{year}_{cfg.imagery.resolution:g}m.tif"


def make_composites(cfg: Config, aoi: gpd.GeoDataFrame, refresh: bool, threads: int) -> None:
    todo = [
        y
        for y in cfg.years
        if refresh or not composite.is_current(composite_path(cfg, y), cfg.imagery)
    ]
    for year in todo:
        log.info("Building the %d composite (minutes to hours)", year)
        composite.build_composite(aoi, year, cfg.imagery, composite_path(cfg, year), threads)


def run(cfg: Config, refresh: bool = False, threads: int = 32) -> pd.DataFrame:
    """Build composites, train, validate, map and write every output.

    Existing composites are reused unless ``refresh`` is set. ``threads`` is the
    number of files to download at the same time.
    """
    layers = read_inputs(cfg)
    aoi, cocoa, other = layers["aoi"], layers["training_cocoa"], layers["training_other"]
    bands, out = cfg.imagery.bands, cfg.output_dir
    (out / "tables").mkdir(parents=True, exist_ok=True)
    (out / "rasters").mkdir(parents=True, exist_ok=True)

    classes = sorted({COCOA, *other["class"]})
    codes = {name: i for i, name in enumerate(classes, start=1)}

    figures.plot_samples(
        aoi,
        cocoa,
        other,
        layers["validation_cocoa"],
        out / "figures" / "samples.png",
        cfg.imagery.epsg,
    )
    make_composites(cfg, aoi, refresh, threads)

    metrics, areas, summary, inputs = [], [], [], []
    for year in cfg.years:
        image = composite_path(cfg, year)
        coverage = composite.coverage_fraction(image, aoi)
        log.info("%d: %.1f%% of the study area has valid imagery", year, 100 * coverage)
        if coverage < 0.95:
            log.warning("%d: raise scenes_per_tile or max_cloud to fill the gaps", year)

        table, counts = training_table(image, cocoa, other, year, bands, cfg.model.block_size_m)
        log.info("%d: %d of %d samples used", year, counts["samples_used"], counts["samples_total"])

        scores = {}
        for spatial in (False, True):
            result, matrix = model.cross_validate(table, bands, cfg.model, spatial)
            split = result["split"].iloc[0]
            metrics.append(result.assign(year=year))
            matrix.to_csv(out / "tables" / f"confusion_{year}_{split}.csv", float_format="%.1f")
            scores[f"f1_cocoa_{split}"] = result["f1_cocoa"].mean()
            scores[f"precision_cocoa_{split}"] = result["precision_cocoa"].mean()

        inputs.append(model.compare_features(table, bands, cfg.model).assign(year=year))

        # Accuracy is measured above, so the final model can use every sample.
        forest = model.new_forest(cfg.model, cfg.model.random_state)
        forest.fit(*model.training_inputs(table, bands, cfg.model.features))
        class_map = model.predict_map(
            forest,
            image,
            codes,
            out / "rasters" / f"landcover_{year}.tif",
            bands,
            cfg.model.features,
        )
        polygons = model.validate_with_polygons(
            class_map, layers["validation_cocoa"], codes, layers["validation_other"]
        )
        areas.append(model.class_areas(class_map, codes).assign(year=year))
        summary.append({"year": year, "coverage": coverage} | counts | scores | polygons)

        figures.plot_composite(image, year, bands, out / "figures" / f"composite_{year}.png")
        figures.plot_class_map(class_map, year, codes, out / "figures" / f"landcover_{year}.png")

    inputs = pd.concat(inputs, ignore_index=True)
    inputs.to_csv(out / "tables" / "feature_comparison.csv", index=False, float_format="%.4f")
    log.info(
        "\nCocoa scores on unseen areas, by model input:\n%s\n",
        inputs.round(3).to_string(index=False),
    )
    metrics = pd.concat(metrics, ignore_index=True)
    figures.plot_accuracy(metrics, out / "figures" / "accuracy.png")
    metrics.to_csv(out / "tables" / "cross_validation.csv", index=False, float_format="%.4f")
    pd.concat(areas).to_csv(out / "tables" / "mapped_area.csv", index=False, float_format="%.1f")
    summary = pd.DataFrame(summary)
    summary.to_csv(out / "tables" / "summary.csv", index=False, float_format="%.4f")
    (out / "tables" / "class_codes.json").write_text(
        json.dumps({"no imagery": model.NO_IMAGERY} | codes, indent=2) + "\n", encoding="utf-8"
    )
    (out / "run.json").write_text(
        json.dumps({"version": __version__, "config": cfg}, default=_plain, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def _plain(value):
    return str(value) if isinstance(value, Path) else vars(value)
