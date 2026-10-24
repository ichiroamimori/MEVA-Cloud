# -*- coding: utf-8 -*-
"""Generate Post-stage relative-contact position targets from a Main result.

Own the shared Main FK pass, Ground Contact and generic target artifact.
Relative Contact computation lives in post_relative_contact; Common IK receives
only canonical body-point World XYZ targets plus Config XYZ weights.
"""
from __future__ import annotations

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
    PositionTargetDefinition,
    position_target_arrays,
)
from server.retarget.robot_runtime_definition import (
    load_robot_runtime_definition_for_config,
)
from server.retarget.post_relative_contact import (
    POST_SPEC_SCHEMA_VERSION, EntityDefinition, RelativeContactTargets, _entity, _entity_world,
    _finite_xyz, _parse_spec, generate_relative_contact_targets,
)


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
    contact: RelativeContactTargets,
) -> Path:
    fields = [
        "frame", "source_frame", "entity", "body", "point",
        "original_x", "original_y", "original_z",
        "correction_x", "correction_y", "correction_z",
        "target_x", "target_y", "target_z",
        "nearest_event_frame", "frame_distance_to_event", "point_distance_m",
        "distance_weight", "time_weight", "final_weight", "first_ratio", "inside_interval",
        "full_correction_x", "full_correction_y", "full_correction_z",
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
                    "nearest_event_frame": int(contact.nearest_event_frame[frame]),
                    "frame_distance_to_event": int(contact.frame_distance_to_event[frame]),
                    "point_distance_m": float(contact.point_distance_m[frame]),
                    "distance_weight": float(contact.distance_weight[frame]),
                    "time_weight": float(contact.time_weight[frame]),
                    "final_weight": float(contact.final_weight[frame]),
                    "first_ratio": float(contact.first_ratio[frame]),
                    "inside_interval": int(contact.start < frame < contact.end),
                    **dict(zip(("full_correction_x", "full_correction_y", "full_correction_z"),
                        (contact.first_full_correction if entity_label == "first"
                         else contact.second_full_correction)[frame].tolist())),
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
    contact_spec = _parse_spec(
        spec, source_frames=source_frames, frame_count=frame_count
    )
    start, end = contact_spec.start, contact_spec.end
    events = contact_spec.events
    debug_csv, frame_space = contact_spec.debug_csv, contact_spec.frame_space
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

    contact = generate_relative_contact_targets(first_original, second_original, contact_spec)
    first_correction, second_correction = contact.first_correction, contact.second_correction
    first_target, second_target = contact.first_target, contact.second_target
    event_frames = np.asarray([event.output_frame for event in events], dtype=np.int64)
    contact_world = first_target[event_frames]
    first_event_correction = first_correction[event_frames]
    second_event_correction = second_correction[event_frames]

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
    arrays["post_release_distance_m"] = np.asarray(contact_spec.release_distance_m)
    arrays["post_event_window_frames"] = np.asarray(contact_spec.event_window_frames, dtype=np.int64)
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
            contact=contact,
        )

    return {
        "schema_version": POST_SPEC_SCHEMA_VERSION,
        "generator": "relative_contact",
        "release_distance_m": contact_spec.release_distance_m,
        "event_window_frames": contact_spec.event_window_frames,
        "event_window_unit": "output_frames",
        "boundary_policy": "zero_at_and_outside_start_end",
        "ratio_policy": "linear_between_events_hold_outer_values",
        "diagnostics": contact.summary(),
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
