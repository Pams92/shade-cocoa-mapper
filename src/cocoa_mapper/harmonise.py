"""Match brightness between scenes, so that satellite passes leave no edges in the map.

Scenes differ in haze, sun angle and viewing angle. Where one pass ends and the
next begins, the same forest can look darker on one side, and a classifier then
maps that edge as a change in land cover. Each scene gets one multiplier per
band, chosen so that places seen by several scenes look the same in all of them.
"""

import logging

import numpy as np

log = logging.getLogger(__name__)

MIN_OVERLAP = 100  # coarse pixels that two scenes must share
MAX_WEIGHT = 2000  # large overlaps do not count for more than this many pixels
RIDGE = 1.0  # weak pull towards "no change", in pixels of evidence
GAIN_LIMITS = (0.5, 2.0)


def scene_gains(stack: np.ndarray) -> np.ndarray:
    """Multipliers for a coarse stack of shape (scene, band, y, x) with NaN gaps.

    Returns an array of shape (scene, band).
    """
    n_scenes, n_bands = stack.shape[:2]
    flat = stack.reshape(n_scenes, n_bands, -1)
    valid = np.isfinite(flat).all(axis=1) & (flat > 0).all(axis=1)
    logs = np.log(np.where(valid[:, None], flat, 1))

    pairs, differences, weights = [], [], []
    for i in range(n_scenes):
        for j in range(i + 1, n_scenes):
            shared = valid[i] & valid[j]
            count = int(shared.sum())
            if count >= MIN_OVERLAP:
                pairs.append((i, j))
                differences.append(np.median(logs[i][:, shared] - logs[j][:, shared], axis=1))
                weights.append(min(count, MAX_WEIGHT))
    if not pairs:
        return np.ones((n_scenes, n_bands))

    # Least squares: gain_i - gain_j should cancel the difference seen in the overlap.
    design = np.zeros((len(pairs), n_scenes))
    for row, (i, j) in enumerate(pairs):
        design[row, i], design[row, j] = 1, -1
    differences, weights = np.array(differences), np.array(weights, dtype=float)
    normal = design.T @ (design * weights[:, None]) + RIDGE * np.eye(n_scenes)
    log_gains = np.linalg.solve(normal, -design.T @ (differences * weights[:, None]))

    def spread(d):
        return 100 * np.expm1(np.average(np.abs(d).mean(axis=1), weights=weights))

    log.info(
        "  brightness difference between overlapping scenes: %.0f%% before, %.0f%% after matching",
        spread(differences),
        spread(differences + design @ log_gains),
    )
    return np.clip(np.exp(log_gains), *GAIN_LIMITS)
