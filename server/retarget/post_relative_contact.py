"""Relative Contact spec, point resolution and pure framewise target generation.

No IK, Ground Contact, motion/artifact saving or independent FK pass lives here.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any
import mujoco
import numpy as np
from server.retarget.position_targets import ORIGIN_POINT_NAME, body_point_world_position

POST_SPEC_SCHEMA_VERSION = "2.0"


@dataclass(frozen=True)
class RelativeContactSpec:
    start: int
    end: int
    events: list[ResolvedEvent]
    debug_csv: bool
    frame_space: str
    release_distance_m: float
    event_window_frames: int


@dataclass(frozen=True)
class EntityDefinition:
    kind: str
    name: str
    body_name: str
    body_id: int
    point_name: str
    local_position: np.ndarray
    geom_id: int | None = None

    @property
    def key(self) -> tuple[str, str]:
        return (self.body_name, self.point_name)


@dataclass(frozen=True)
class ResolvedEvent:
    requested_frame: int
    output_frame: int
    source_frame: float
    first_ratio: float


def _finite_xyz(value: Any, field: str) -> np.ndarray:
    arr = np.asarray(value, dtype=np.float64)
    if arr.shape != (3,) or not np.all(np.isfinite(arr)):
        raise ValueError(f"{field} must contain three finite values")
    return arr


def _ratio(value: Any, field: str) -> float:
    ratio = float(value)
    if not np.isfinite(ratio) or not 0.0 <= ratio <= 1.0:
        raise ValueError(f"{field} must be a finite value in 0..1")
    return ratio


def _quat_wxyz_to_matrix(value: Any) -> np.ndarray:
    quat = np.asarray(value, dtype=np.float64)
    if quat.shape != (4,) or not np.all(np.isfinite(quat)):
        raise ValueError("GEOM quaternion must contain four finite values")
    norm = float(np.linalg.norm(quat))
    if norm <= 1e-12:
        raise ValueError("GEOM quaternion is degenerate")
    w, x, y, z = quat / norm
    return np.asarray([
        [1.0 - 2.0 * (y*y + z*z), 2.0 * (x*y - z*w), 2.0 * (x*z + y*w)],
        [2.0 * (x*y + z*w), 1.0 - 2.0 * (x*x + z*z), 2.0 * (y*z - x*w)],
        [2.0 * (x*z - y*w), 2.0 * (y*z + x*w), 1.0 - 2.0 * (x*x + y*y)],
    ], dtype=np.float64)


def _entity(model: mujoco.MjModel, raw: Any, label: str) -> EntityDefinition:
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be an object")
    kind = str(raw.get("type") or "").strip().lower()
    name = str(raw.get("name") or "").strip()
    local_xyz = _finite_xyz(raw.get("local_xyz_m", [0.0, 0.0, 0.0]), f"{label}.local_xyz_m")
    if kind not in {"link", "geom"} or not name:
        raise ValueError(f"{label} requires type=link|geom and a name")
    if kind == "link":
        body_id = int(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name))
        if body_id < 0:
            raise ValueError(f"{label} Link not found: {name}")
        is_origin = bool(np.allclose(local_xyz, 0.0, atol=0.0, rtol=0.0))
        return EntityDefinition(
            kind=kind,
            name=name,
            body_name=name,
            body_id=body_id,
            point_name=ORIGIN_POINT_NAME if is_origin else f"{label}_contact",
            local_position=local_xyz.copy(),
        )

    geom_id = int(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, name))
    if geom_id < 0:
        raise ValueError(f"{label} GEOM not found or unnamed: {name}")
    body_id = int(model.geom_bodyid[geom_id])
    body_name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, body_id)
    if not body_name:
        raise ValueError(f"{label} GEOM has no named parent Body: {name}")
    geom_rotation_in_body = _quat_wxyz_to_matrix(model.geom_quat[geom_id])
    body_local_position = (
        np.asarray(model.geom_pos[geom_id], dtype=np.float64)
        + geom_rotation_in_body @ local_xyz
    )
    is_geom_origin = bool(np.allclose(local_xyz, 0.0, atol=0.0, rtol=0.0))
    return EntityDefinition(
        kind=kind,
        name=name,
        body_name=str(body_name),
        body_id=body_id,
        point_name=name if is_geom_origin else f"{label}_contact",
        local_position=body_local_position,
        geom_id=geom_id,
    )


def _entity_world(data: mujoco.MjData, entity: EntityDefinition) -> np.ndarray:
    return body_point_world_position(data, entity.body_id, entity.local_position)


def _resolve_frame(
    requested: int,
    *,
    frame_space: str,
    source_frames: np.ndarray,
    frame_count: int,
    field: str,
) -> int:
    if isinstance(requested, bool) or not isinstance(requested, (int, np.integer)):
        raise ValueError(f"{field} must be an integer frame")
    requested = int(requested)
    if frame_space == "output":
        if not 0 <= requested < frame_count:
            raise ValueError(f"{field} is outside output frame range: {requested}")
        return requested
    if frame_space != "source":
        raise ValueError("frame_space must be 'source' or 'output'")
    if len(source_frames) != frame_count:
        raise ValueError("Main source-frame timeline length mismatch")
    lo = float(np.min(source_frames))
    hi = float(np.max(source_frames))
    if requested < lo or requested > hi:
        raise ValueError(
            f"{field} is outside source frame range {lo:g}..{hi:g}: {requested}"
        )
    return int(np.argmin(np.abs(source_frames - float(requested))))


def _parse_spec(
    spec: dict[str, Any], *, source_frames: np.ndarray, frame_count: int
) -> RelativeContactSpec:
    migration = (
        'Post spec requires schema_version="2.0", generator="relative_contact", '
        'release_distance_m > 0 and event_window_frames >= 0. '
        'Migrate old schema 1.1/clap explicitly; the old algorithm is no longer supported.'
    )
    if spec.get("schema_version") != POST_SPEC_SCHEMA_VERSION:
        raise ValueError(migration)
    if spec.get("generator") != "relative_contact":
        raise ValueError(migration)
    distance = spec.get("release_distance_m")
    if (isinstance(distance, bool) or not isinstance(distance, (int, float))
            or not np.isfinite(distance) or distance <= 0):
        raise ValueError("release_distance_m must be a finite positive number. " + migration)
    window = spec.get("event_window_frames")
    if isinstance(window, bool) or not isinstance(window, int) or window < 0:
        raise ValueError("event_window_frames must be a non-negative integer. " + migration)
    source_frames = np.asarray(source_frames, dtype=np.float64)
    if source_frames.shape != (frame_count,) or not np.all(np.isfinite(source_frames)):
        raise ValueError("Main source-frame timeline must contain one finite value per frame")
    frame_space = str(spec.get("frame_space") or "source").strip().lower()
    start = _resolve_frame(
        spec.get("start_frame"), frame_space=frame_space,
        source_frames=source_frames, frame_count=frame_count, field="start_frame",
    )
    end = _resolve_frame(
        spec.get("end_frame"), frame_space=frame_space,
        source_frames=source_frames, frame_count=frame_count, field="end_frame",
    )
    if start >= end:
        raise ValueError("Post start_frame must resolve before end_frame")
    default_first_ratio = _ratio(spec.get("first_ratio", 0.5), "first_ratio")
    raw_events = spec.get("events")
    if not isinstance(raw_events, list) or not raw_events:
        raise ValueError("Post spec requires at least one event")
    events: list[ResolvedEvent] = []
    seen_output: set[int] = set()
    for raw in raw_events:
        if not isinstance(raw, dict):
            raise ValueError("Each Post event must be an object")
        requested = raw.get("frame")
        output = _resolve_frame(
            requested, frame_space=frame_space, source_frames=source_frames,
            frame_count=frame_count, field="event.frame",
        )
        if not start < output < end:
            raise ValueError("Every Post event must resolve strictly inside start/end")
        if output in seen_output:
            raise ValueError(
                "Two Post event frames resolve to the same output frame; choose wider spacing"
            )
        seen_output.add(output)
        first_ratio = _ratio(raw.get("first_ratio", default_first_ratio), "event.first_ratio")
        events.append(ResolvedEvent(
            requested_frame=requested,
            output_frame=output,
            source_frame=float(source_frames[output]),
            first_ratio=first_ratio,
        ))
    events.sort(key=lambda item: item.output_frame)
    debug_csv = spec.get("debug_csv", False)
    if not isinstance(debug_csv, bool):
        raise ValueError("debug_csv must be a boolean")
    return RelativeContactSpec(start, end, events, debug_csv, frame_space, float(distance), window)


def _contact_corrections(
    first_world: np.ndarray, second_world: np.ndarray, first_ratio: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return contact World XYZ and the two corrections for one event.

    first_ratio=0 keeps the second point fixed; first_ratio=1 keeps the first
    point fixed; 0.5 meets at the original midpoint.
    """
    p_first = _finite_xyz(first_world, "first_world")
    p_second = _finite_xyz(second_world, "second_world")
    ratio = _ratio(first_ratio, "first_ratio")
    contact = ratio * p_first + (1.0 - ratio) * p_second
    return contact, contact - p_first, contact - p_second


@dataclass(frozen=True)
class RelativeContactTargets:
    first_target: np.ndarray
    second_target: np.ndarray
    first_full_correction: np.ndarray
    second_full_correction: np.ndarray
    first_correction: np.ndarray
    second_correction: np.ndarray
    point_distance_m: np.ndarray
    nearest_event_frame: np.ndarray
    frame_distance_to_event: np.ndarray
    distance_weight: np.ndarray
    time_weight: np.ndarray
    final_weight: np.ndarray
    first_ratio: np.ndarray
    start: int
    end: int

    def summary(self) -> dict:
        """Compact diagnostics always saved in the Post Config snapshot."""
        magnitude = np.maximum(
            np.linalg.norm(self.first_correction, axis=1),
            np.linalg.norm(self.second_correction, axis=1),
        )
        return {
            "frame_count": len(self.final_weight),
            "corrected_frame_count": int(np.count_nonzero(self.final_weight)),
            "max_point_distance_m": float(np.max(self.point_distance_m)),
            "max_correction_m": float(np.max(magnitude)),
            "max_final_weight": float(np.max(self.final_weight)),
            "start_boundary_step_m": float(magnitude[self.start + 1]),
            "end_boundary_step_m": float(magnitude[self.end - 1]),
        }


def generate_relative_contact_targets(
    first_world: np.ndarray, second_world: np.ndarray, spec: RelativeContactSpec,
) -> RelativeContactTargets:
    """Generate targets from original Main positions, never event-vector knots.

    Nearest-event lookup uses O(F log E) time and O(F + E) memory. Ties select
    the earlier event for diagnostics; max time weight is unaffected by ties.
    Distance/time components are diagnostic raw weights; final_weight alone
    applies the strict interval mask. N always counts output frames.
    """
    first = np.asarray(first_world, dtype=np.float64)
    second = np.asarray(second_world, dtype=np.float64)
    if (first.ndim != 2 or first.shape[1] != 3 or second.shape != first.shape
            or not np.all(np.isfinite(first)) or not np.all(np.isfinite(second))):
        raise ValueError("Relative Contact positions must be finite matching (frames, 3) arrays")
    frames = np.arange(len(first), dtype=np.int64)
    events = np.asarray([event.output_frame for event in spec.events], dtype=np.int64)
    if (not 0 <= spec.start < spec.end < len(first) or len(events) == 0
            or np.any(np.diff(events) <= 0)
            or np.any(events <= spec.start) or np.any(events >= spec.end)):
        raise ValueError("Resolved Relative Contact events must be sorted strictly inside start/end")
    insertion = np.searchsorted(events, frames)
    left = events[np.clip(insertion - 1, 0, len(events) - 1)]
    right = events[np.clip(insertion, 0, len(events) - 1)]
    nearest = np.where(np.abs(frames - left) <= np.abs(frames - right), left, right)
    frame_distance = np.abs(frames - nearest)
    distance = np.linalg.norm(first - second, axis=1)
    distance_weight = np.clip(1.0 - distance / spec.release_distance_m, 0.0, 1.0)
    time_weight = np.maximum(1.0 - frame_distance / (spec.event_window_frames + 1), 0.0)
    weight = np.maximum(distance_weight, time_weight)
    weight[(frames <= spec.start) | (frames >= spec.end)] = 0.0
    ratio = np.interp(frames, events, [event.first_ratio for event in spec.events])
    difference = second - first
    first_full = (1.0 - ratio[:, None]) * difference
    second_full = -ratio[:, None] * difference
    first_correction = weight[:, None] * first_full
    second_correction = weight[:, None] * second_full
    return RelativeContactTargets(
        first + first_correction, second + second_correction,
        first_full, second_full, first_correction, second_correction,
        distance, nearest, frame_distance, distance_weight, time_weight, weight, ratio,
        spec.start, spec.end,
    )


