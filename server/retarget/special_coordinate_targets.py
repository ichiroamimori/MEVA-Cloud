"""Special coordinate calculations; no IK tasks or weights are created here.

Ground Contact and Post relative contact generate canonical position targets.
Config supplies their weights independently when Common IK prepares its tasks.
"""
from __future__ import annotations

import numpy as np

from server.retarget.main_calibration import preprocess_gcp


def ground_contact_target_z(base_z: np.ndarray, corrected_gcp: np.ndarray) -> np.ndarray:
    """Translate all four sole points by the Z correction of the lowest point."""
    base_z = np.asarray(base_z, dtype=np.float64)
    corrected_gcp = np.asarray(corrected_gcp, dtype=np.float64)
    if base_z.ndim != 2 or base_z.shape[1] != 4:
        raise ValueError("Ground Contact requires four sole Z values per frame")
    if corrected_gcp.shape != (len(base_z),):
        raise ValueError("Ground Contact GCP frame count differs from sole positions")
    if not np.all(np.isfinite(base_z)) or not np.all(np.isfinite(corrected_gcp)):
        raise ValueError("Ground Contact inputs must be finite")
    minimum = np.min(base_z, axis=1)
    target_minimum = (1.0 - corrected_gcp) * np.maximum(minimum, 0.0)
    return base_z + (target_minimum - minimum)[:, None]


def ground_contact_targets(
    base_xyz, point_names, ca, ff, *, fps, smoothing_ms, min_offset,
    max_offset, power_number,
):
    """Select CA/FF by the lowest sole point, preprocess GCP, and correct Z.

    X/Y remain the supplied trajectory; only Config decides their IK weights.
    Returns XYZ, minimum indices, selected raw GCP, smoothed GCP, corrected GCP.
    """
    xyz = np.asarray(base_xyz, dtype=np.float64).copy()
    if not all(np.isfinite(v) for v in (fps, smoothing_ms, min_offset, max_offset, power_number)):
        raise ValueError("Ground Contact settings must be finite")
    if fps <= 0 or smoothing_ms < 0 or not 0 <= min_offset < max_offset <= 1 or power_number <= 0:
        raise ValueError("Invalid Ground Contact FPS, smoothing, offsets, or power")
    if xyz.ndim != 3 or xyz.shape[1:] != (4, 3) or not np.all(np.isfinite(xyz)):
        raise ValueError("Ground Contact requires finite (frames, 4, 3) sole positions")
    if len(point_names) != 4 or any(not str(p).startswith(("CA", "FF")) for p in point_names):
        raise ValueError("Ground Contact requires CA/FF sole point names")
    ca, ff = np.asarray(ca, dtype=float), np.asarray(ff, dtype=float)
    if any(a.shape != (len(xyz),) or not np.all(np.isfinite(a)) for a in (ca, ff)):
        raise ValueError("Ground Contact requires finite CA/FF GCP for every frame")
    minimum = np.argmin(xyz[:, :, 2], axis=1).astype(np.int64)
    raw = np.where([str(point_names[i]).startswith("CA") for i in minimum], ca, ff)
    smoothed, corrected, _ = preprocess_gcp(
        raw, sampling_rate_hz=fps, smoothing_ms=smoothing_ms,
        min_offset=min_offset, max_offset=max_offset, power_number=power_number,
    )
    corrected = np.clip(corrected, 0.0, 1.0)
    xyz[:, :, 2] = ground_contact_target_z(xyz[:, :, 2], corrected)
    return xyz, minimum, raw, smoothed, corrected
