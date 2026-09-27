# -*- coding: utf-8 -*-
"""Generate Post-stage relative-contact position targets from a Main result.

This module intentionally knows about the *meaning* of a relative-contact event
(e.g. a clap).  Common IK does not: it only receives canonical body-point World
XYZ targets plus Config XYZ weights.
"""
from __future__ import annotations

from dataclasses import dataclass
import csv
from pathlib import Path
from typing import Any

import mujoco
import numpy as np

from server.retarget.foot_support import load_foot_support_definition
from server.retarget.main_calibration import (
    _free_joint_qpos_addr,
    _hinge_joints,
    _qpos_from_primary_frame,
)
from server.retarget.main_target import SCHEMA_VERSION, load_main_target
from server.retarget.primary_target import load_primary_target
from server.retarget.special_coordinate_targets import ground_contact_targets
from server.retarget.motion_io import load_motion
from server.retarget.position_targets import (
    ORIGIN_POINT_NAME,
    PositionTargetDefinition,
    position_target_arrays,
)
from server.retarget.robot_runtime_definition import (
    load_robot_runtime_definition_for_config,
)


POST_SPEC_SCHEMA_VERSION = "1.1"


def _ground_contact_source(base_target: dict, main_target_path: Path) -> dict:
    """Use preserved sensor channels, or read the existing Primary artifact.

    Older Main artifacts are read without migration. Never substitute Main's
    corrected/selected GCP: the lowest point and Post settings may differ.
    """
    keys = [f"gcp_{side}_{part}" for side in ("left", "right") for part in ("ca", "ff")]
    if all(key in base_target for key in keys):
        return {key: np.asarray(base_target[key]) for key in keys}
    primary_dir = main_target_path.parent.parent
    path = primary_dir / f"{primary_dir.name}_primary_target.npz"
    if not path.is_file():
        raise ValueError(f"Post Ground Contact requires raw CA/FF GCP from Primary target: {path}")
    source = load_primary_target(path)
    for key in ("source_frame_float", "source_frame_nearest", "target_fps"):
        actual, expected = np.asarray(source[key]), np.asarray(base_target[key])
        if actual.shape != expected.shape or not np.allclose(actual, expected, atol=1e-6, rtol=0):
            raise ValueError("Post Ground Contact Primary and Main target timelines differ")
    return {key: np.asarray(source[key]) for key in keys}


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
    body_position = np.asarray(data.xpos[entity.body_id], dtype=np.float64)
    body_rotation = np.asarray(data.xmat[entity.body_id], dtype=np.float64).reshape(3, 3)
    return body_position + body_rotation @ entity.local_position


def _resolve_frame(
    requested: int,
    *,
    frame_space: str,
    source_frames: np.ndarray,
    frame_count: int,
    field: str,
) -> int:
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
) -> tuple[int, int, list[ResolvedEvent], bool, str]:
    if str(spec.get("schema_version") or "") != POST_SPEC_SCHEMA_VERSION:
        raise ValueError(
            f"Post spec schema_version must be {POST_SPEC_SCHEMA_VERSION}"
        )
    generator = str(spec.get("generator") or "relative_contact").strip().lower()
    if generator not in {"relative_contact", "clap"}:
        raise ValueError("Post spec generator must be relative_contact or clap")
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
        requested = int(raw.get("frame"))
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
    debug_csv = bool(spec.get("debug_csv", False))
    return start, end, events, debug_csv, frame_space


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


def _piecewise_linear_correction(
    frame_count: int,
    *,
    start: int,
    end: int,
    events: list[ResolvedEvent],
    event_values: np.ndarray,
) -> np.ndarray:
    """Interpolate correction, not absolute position, through one knot sequence."""
    event_values = np.asarray(event_values, dtype=np.float64)
    if event_values.shape != (len(events), 3):
        raise ValueError("Event correction array shape mismatch")
    knots = [start] + [event.output_frame for event in events] + [end]
    values = np.vstack((np.zeros((1, 3)), event_values, np.zeros((1, 3))))
    correction = np.zeros((frame_count, 3), dtype=np.float64)
    for left, right, value_left, value_right in zip(
        knots[:-1], knots[1:], values[:-1], values[1:]
    ):
        span = right - left
        if span <= 0:
            raise ValueError("Post correction knots must be strictly increasing")
        u = np.arange(span + 1, dtype=np.float64) / float(span)
        correction[left:right + 1] = (
            value_left[None, :] * (1.0 - u[:, None])
            + value_right[None, :] * u[:, None]
        )
    correction[:start] = 0.0
    correction[end + 1:] = 0.0
    return correction


def _write_debug_csv(
    path: Path,
    *,
    main_motion: dict[str, Any],
    first: EntityDefinition,
    second: EntityDefinition,
    first_original: np.ndarray,
    second_original: np.ndarray,
    first_correction: np.ndarray,
    second_correction: np.ndarray,
) -> Path:
    fields = [
        "frame", "source_frame", "entity", "body", "point",
        "original_x", "original_y", "original_z",
        "correction_x", "correction_y", "correction_z",
        "target_x", "target_y", "target_z",
    ]
    source = np.asarray(main_motion.get("source_frame_float", np.arange(len(first_original))))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for frame in range(len(first_original)):
            for entity_label, entity, original, correction in (
                ("first", first, first_original, first_correction),
                ("second", second, second_original, second_correction),
            ):
                target = original[frame] + correction[frame]
                writer.writerow({
                    "frame": frame,
                    "source_frame": float(source[frame]),
                    "entity": entity_label,
                    "body": entity.body_name,
                    "point": entity.point_name,
                    "original_x": float(original[frame, 0]),
                    "original_y": float(original[frame, 1]),
                    "original_z": float(original[frame, 2]),
                    "correction_x": float(correction[frame, 0]),
                    "correction_y": float(correction[frame, 1]),
                    "correction_z": float(correction[frame, 2]),
                    "target_x": float(target[0]),
                    "target_y": float(target[1]),
                    "target_z": float(target[2]),
                })
    return path


def build_post_target(
    *,
    repo_root: Path,
    output_path: Path,
    main_motion_path: Path,
    main_target_path: Path,
    cfg: dict[str, Any],
    spec: dict[str, Any],
    debug_csv_path: Path | None = None,
) -> dict[str, Any]:
    """Create a Main-compatible target NPZ with added relative-contact points."""
    main_motion = load_motion(main_motion_path)
    base_target = load_main_target(
        main_target_path, expected_frames=len(main_motion["root_pos"]),
        expected_fps=float(main_motion["fps"]), allow_legacy_for_post=True,
    )
    runtime = load_robot_runtime_definition_for_config(repo_root, cfg)
    model = runtime.model
    frame_count = len(np.asarray(main_motion["root_pos"]))
    if frame_count != len(np.asarray(base_target["frame"])):
        raise ValueError("Main motion and Main target frame counts differ")
    source_frames = np.asarray(
        main_motion.get("source_frame_float", np.arange(frame_count)), dtype=np.float64
    )
    if not np.allclose(base_target["source_frame_float"], source_frames, atol=1e-8, rtol=0):
        raise ValueError("Main motion and Main target source timelines differ")
    start, end, events, debug_csv, frame_space = _parse_spec(
        spec, source_frames=source_frames, frame_count=frame_count
    )
    first = _entity(model, spec.get("first"), "first")
    second = _entity(model, spec.get("second"), "second")
    if first.key == second.key:
        raise ValueError("Post first and second targets must identify different points")

    support = load_foot_support_definition(model, cfg)
    if support is None:
        raise ValueError("Post requires Robot Foot support metadata")
    for side in ("left", "right"):
        item = support.sides[side]
        if (
            str(np.asarray(base_target.get(f"{side}_support_body", "")).item())
            != item.body_name
            or f"{side}_support_local_position" not in base_target
            or not np.allclose(
                base_target[f"{side}_support_local_position"], item.local_positions,
                atol=1e-12, rtol=0,
            )
        ):
            raise ValueError(f"Main target {side} Foot support does not match Robot manifest")
    foot_definitions: list[PositionTargetDefinition] = []
    for side in ("left", "right"):
        item = support.sides[side]
        foot_definitions.extend(
            PositionTargetDefinition(
                body_name=item.body_name,
                point_name=str(point_name),
                local_position=np.asarray(item.local_positions[index], dtype=np.float64),
            )
            for index, point_name in enumerate(item.names)
        )
    foot_keys = {definition.key for definition in foot_definitions}
    if first.key in foot_keys or second.key in foot_keys:
        raise ValueError("Post contact points must not reuse canonical Foot support keys")

    link_names = [str(value) for value in np.asarray(base_target["link_names"])]
    link_ids = [
        int(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name))
        for name in link_names
    ]
    if any(value < 0 for value in link_ids):
        raise ValueError("Post target Mapping body is missing from Robot model")
    pelvis = runtime.pelvis_reference
    if (
        str(np.asarray(base_target.get("pelvis_reference_body", "")).item()) != pelvis.body_name
        or "pelvis_reference_local_position" not in base_target
        or not np.allclose(
            base_target["pelvis_reference_local_position"], pelvis.local_position,
            atol=1e-12, rtol=0,
        )
    ):
        raise ValueError("Main target Pelvis Reference does not match Robot manifest")
    pelvis_id = int(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, pelvis.body_name))
    if pelvis_id < 0:
        raise ValueError(f"Post Pelvis body not found: {pelvis.body_name}")
    foot_body_ids = {
        side: int(mujoco.mj_name2id(
            model, mujoco.mjtObj.mjOBJ_BODY, support.sides[side].body_name
        ))
        for side in ("left", "right")
    }

    free_qadr = _free_joint_qpos_addr(model)
    hinges = _hinge_joints(model)
    initial_qpos = np.empty((frame_count, model.nq), dtype=np.float64)
    link_quat = np.empty((frame_count, len(link_names), 4), dtype=np.float64)
    pelvis_quat = np.empty((frame_count, 4), dtype=np.float64)
    pelvis_body_xyz = np.empty((frame_count, 3), dtype=np.float64)
    pelvis_reference_xyz = np.empty((frame_count, 3), dtype=np.float64)
    directions = {
        side: np.empty((frame_count, 3), dtype=np.float64)
        for side in ("left", "right")
    }
    foot_xyz = np.empty((frame_count, 8, 3), dtype=np.float64)
    first_original = np.empty((frame_count, 3), dtype=np.float64)
    second_original = np.empty((frame_count, 3), dtype=np.float64)

    data = mujoco.MjData(model)
    for frame in range(frame_count):
        q = _qpos_from_primary_frame(model, main_motion, frame, free_qadr, hinges)
        initial_qpos[frame] = q
        data.qpos[:] = q
        mujoco.mj_forward(model, data)
        link_quat[frame] = np.asarray(data.xquat[link_ids], dtype=np.float64)
        pelvis_quat[frame] = np.asarray(data.xquat[pelvis_id], dtype=np.float64)
        pelvis_body_xyz[frame] = np.asarray(data.xpos[pelvis_id], dtype=np.float64)
        pelvis_reference_xyz[frame] = pelvis.world_position(model, data)
        for side in ("left", "right"):
            vector = np.asarray(data.xpos[foot_body_ids[side]], dtype=np.float64) - pelvis_reference_xyz[frame]
            norm = float(np.linalg.norm(vector))
            if norm <= 1e-12 or not np.isfinite(norm):
                raise ValueError(f"Post {side} Pelvis-to-Foot direction is degenerate")
            directions[side][frame] = vector / norm
            item = support.sides[side]
            rotation = np.asarray(data.xmat[foot_body_ids[side]], dtype=np.float64).reshape(3, 3)
            origin = np.asarray(data.xpos[foot_body_ids[side]], dtype=np.float64)
            base = 0 if side == "left" else 4
            foot_xyz[frame, base:base + 4] = (
                origin[None, :] + np.asarray(item.local_positions, dtype=np.float64) @ rotation.T
            )
        first_original[frame] = _entity_world(data, first)
        second_original[frame] = _entity_world(data, second)

    first_event_correction = np.empty((len(events), 3), dtype=np.float64)
    second_event_correction = np.empty((len(events), 3), dtype=np.float64)
    contact_world = np.empty((len(events), 3), dtype=np.float64)
    for index, event in enumerate(events):
        frame = event.output_frame
        contact, correction_first, correction_second = _contact_corrections(
            first_original[frame], second_original[frame], event.first_ratio
        )
        contact_world[index] = contact
        first_event_correction[index] = correction_first
        second_event_correction[index] = correction_second

    first_correction = _piecewise_linear_correction(
        frame_count, start=start, end=end, events=events,
        event_values=first_event_correction,
    )
    second_correction = _piecewise_linear_correction(
        frame_count, start=start, end=end, events=events,
        event_values=second_event_correction,
    )
    first_target = first_original + first_correction
    second_target = second_original + second_correction

    # Ground Contact is a special coordinate calculation, not an implicit
    # instruction to preserve Main's sole positions. The Main pose remains
    # initial_qpos; Post Config determines the new contact targets and weights.
    ground_source = _ground_contact_source(base_target, main_target_path)
    ground_cfg = cfg.get("main", {})
    ground_arrays = dict(ground_source)
    for side, offset in (("left", 0), ("right", 4)):
        xyz, minimum, raw, smoothed, corrected = ground_contact_targets(
            foot_xyz[:, offset:offset + 4], support.sides[side].names,
            ground_source[f"gcp_{side}_ca"], ground_source[f"gcp_{side}_ff"],
            fps=float(main_motion["fps"]),
            smoothing_ms=float(ground_cfg.get("gcp_smoothing_ms", 150.0)),
            min_offset=float(ground_cfg.get("gcp_min_offset", 0.2)),
            max_offset=float(ground_cfg.get("gcp_max_offset", 0.99)),
            power_number=float(ground_cfg.get("gcp_power_number", ground_cfg.get("gcp_multiplier", 2.0))),
        )
        foot_xyz[:, offset:offset + 4] = xyz
        ground_arrays.update({
            f"{side}_gcp_raw": raw, f"{side}_gcp_smoothed": smoothed,
            f"{side}_gcp_corrected": corrected,
            f"{side}_min_geom_index": minimum,
        })

    definitions = foot_definitions + [
        PositionTargetDefinition(
            body_name=first.body_name,
            point_name=first.point_name,
            local_position=first.local_position,
        ),
        PositionTargetDefinition(
            body_name=second.body_name,
            point_name=second.point_name,
            local_position=second.local_position,
        ),
    ]
    xyz = np.concatenate((foot_xyz, first_target[:, None, :], second_target[:, None, :]), axis=1)
    position_arrays = position_target_arrays(definitions, xyz)

    arrays = {key: np.asarray(value).copy() for key, value in base_target.items()}
    arrays.update(position_arrays)
    arrays.update(ground_arrays)
    arrays["special_coordinate_processors"] = np.asarray(["ground_contact", "relative_contact"])
    arrays["schema_version"] = np.asarray(SCHEMA_VERSION)
    arrays["initial_qpos"] = initial_qpos
    arrays["pelvis_target_xyz"] = pelvis_body_xyz
    arrays["pelvis_reference_target_xyz"] = pelvis_reference_xyz
    arrays["pelvis_target_quat"] = pelvis_quat
    arrays["link_target_quat"] = link_quat
    arrays["left_pelvis_to_foot_direction"] = directions["left"]
    arrays["right_pelvis_to_foot_direction"] = directions["right"]
    arrays["left_geom_target_z"] = foot_xyz[:, :4, 2]
    arrays["right_geom_target_z"] = foot_xyz[:, 4:, 2]
    arrays["left_min_geom_index"] = np.argmin(foot_xyz[:, :4, 2], axis=1).astype(np.int64)
    arrays["right_min_geom_index"] = np.argmin(foot_xyz[:, 4:, 2], axis=1).astype(np.int64)
    arrays["target_stage"] = np.asarray("post")
    arrays["post_spec_schema_version"] = np.asarray(POST_SPEC_SCHEMA_VERSION)
    arrays["post_start_output_frame"] = np.asarray(start, dtype=np.int64)
    arrays["post_end_output_frame"] = np.asarray(end, dtype=np.int64)
    arrays["post_event_output_frame"] = np.asarray([event.output_frame for event in events], dtype=np.int64)
    arrays["post_event_first_ratio"] = np.asarray([event.first_ratio for event in events], dtype=np.float64)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output_path, **arrays)
    load_main_target(output_path, expected_frames=frame_count, expected_fps=float(main_motion["fps"]))

    if debug_csv and debug_csv_path is not None:
        _write_debug_csv(
            debug_csv_path,
            main_motion=main_motion,
            first=first,
            second=second,
            first_original=first_original,
            second_original=second_original,
            first_correction=first_correction,
            second_correction=second_correction,
        )

    return {
        "frame_space": frame_space,
        "start_requested": int(spec["start_frame"]),
        "end_requested": int(spec["end_frame"]),
        "start_output_frame": start,
        "end_output_frame": end,
        "first": {
            "type": first.kind, "name": first.name, "body": first.body_name,
            "point": first.point_name, "local_position": first.local_position.tolist(),
            "source_local_xyz_m": _finite_xyz(spec["first"].get("local_xyz_m", [0, 0, 0]), "first.local_xyz_m").tolist(),
        },
        "second": {
            "type": second.kind, "name": second.name, "body": second.body_name,
            "point": second.point_name, "local_position": second.local_position.tolist(),
            "source_local_xyz_m": _finite_xyz(spec["second"].get("local_xyz_m", [0, 0, 0]), "second.local_xyz_m").tolist(),
        },
        "events": [
            {
                "requested_frame": event.requested_frame,
                "output_frame": event.output_frame,
                "source_frame": event.source_frame,
                "first_ratio": event.first_ratio,
                "contact_world_xyz_m": contact_world[index].tolist(),
                "first_correction_xyz_m": first_event_correction[index].tolist(),
                "second_correction_xyz_m": second_event_correction[index].tolist(),
            }
            for index, event in enumerate(events)
        ],
        "debug_csv": debug_csv,
    }
