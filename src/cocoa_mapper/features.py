"""Inputs for the classifier: band values and spectral indices.

An index is a ratio of two bands. A change that makes both bands brighter or
darker cancels out, so indices suffer less from haze and lighting than bands do.
"""

import numpy as np

INDICES = {
    "ndvi": ("nir", "red"),  # green vegetation
    "gndvi": ("nir", "green"),  # chlorophyll
    "ndre": ("nir08", "rededge1"),  # chlorophyll in dense canopy
    "ndmi": ("nir08", "swir16"),  # canopy moisture
    "nbr": ("nir08", "swir22"),  # woody cover and bare ground
    "mndwi": ("green", "swir16"),  # open water
}
FEATURE_SETS = ("bands", "indices", "bands+indices")
ORIGINAL_BANDS = ("blue", "green", "red", "nir")  # used by the first version


def make_features(pixels: np.ndarray, bands: list[str], feature_set: str) -> np.ndarray:
    """Turn band values of shape (pixel, band) into classifier inputs."""
    if feature_set not in FEATURE_SETS:
        raise ValueError(f"model.features must be one of: {', '.join(FEATURE_SETS)}")
    parts = []
    if "bands" in feature_set:
        parts.append(pixels)
    if "indices" in feature_set:
        for a, b in INDICES.values():
            if a in bands and b in bands:
                va, vb = pixels[:, bands.index(a)], pixels[:, bands.index(b)]
                total = va + vb
                ratio = np.divide(va - vb, total, out=np.zeros_like(total), where=total > 0)
                parts.append(ratio[:, None])
    if not parts:
        raise ValueError("None of the indices can be made from the bands in the config")
    return np.hstack(parts).astype("float32")
