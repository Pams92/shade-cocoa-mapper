"""Load and check the workflow settings."""

from dataclasses import dataclass, field, fields
from pathlib import Path

import yaml

ALL_BANDS = (
    "blue",
    "green",
    "red",
    "rededge1",
    "rededge2",
    "rededge3",
    "nir",
    "nir08",
    "swir16",
    "swir22",
)


@dataclass
class DataConfig:
    aoi: Path
    training_cocoa: Path
    training_other: Path
    validation_cocoa: Path
    validation_other: Path | None = None


@dataclass
class ImageryConfig:
    stac_url: str = "https://earth-search.aws.element84.com/v1"
    collection: str = "sentinel-2-l2a"
    bands: list[str] = field(default_factory=lambda: list(ALL_BANDS))
    cloud_band: str = "scl"
    clear_scl_codes: list[int] = field(default_factory=lambda: [4, 5, 6, 11])
    max_cloud: float = 40
    scenes_per_tile: int = 8
    match_brightness: bool = True
    resolution: float = 20
    epsg: int = 32635


@dataclass
class ModelConfig:
    features: str = "bands+indices"
    n_estimators: int = 300
    repeats: int = 10
    folds: int = 4
    block_size_m: float = 5000
    random_state: int = 42


@dataclass
class Config:
    data: DataConfig
    output_dir: Path
    years: list[int]
    imagery: ImageryConfig = field(default_factory=ImageryConfig)
    model: ModelConfig = field(default_factory=ModelConfig)


def _build(cls, values: dict | None, section: str):
    values = values or {}
    unknown = set(values) - {f.name for f in fields(cls)}
    if unknown:
        raise ValueError(f"Unknown setting(s) in '{section}': {', '.join(sorted(unknown))}")
    return cls(**values)


def load_config(path: str | Path) -> Config:
    """Read a YAML config. Relative paths are resolved from the config's folder."""
    path = Path(path).resolve()
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    unknown = set(raw) - {f.name for f in fields(Config)}
    if unknown:
        raise ValueError(f"Unknown setting(s): {', '.join(sorted(unknown))}")

    data = {k: (path.parent / v if v else None) for k, v in raw["data"].items()}
    return Config(
        data=_build(DataConfig, data, "data"),
        output_dir=path.parent / raw.get("output_dir", "outputs"),
        years=[int(y) for y in raw["years"]],
        imagery=_build(ImageryConfig, raw.get("imagery"), "imagery"),
        model=_build(ModelConfig, raw.get("model"), "model"),
    )
