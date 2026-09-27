# -*- coding: utf-8 -*-
"""Prepare Main preprocessing context and solver-facing IK tasks."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
import mujoco
import mink

from server.retarget.ik_solver import (
    IKDiagnosticTarget,
    IKFrameSpec,
    IKSequenceResult,
    PreparedIKFrame,
    SolverSettings,
    build_solver_settings,
    extract_output,
)
from server.retarget.mapping_tasks import (
    DEFAULT_RELATIVE_DIRECTION_GAIN,
    RelativeDirectionTask,
    axis_angle_deg,
    quat_angle_deg,
    quat_rotate_vec,
)
from server.retarget.main_calibration import (
    CalibrationSettings,
    analyze_main_calibration,
    preprocess_gcp,
)
from server.retarget.check_offsets import load_approved_offsets
from server.retarget.support_state import SupportState
from server.retarget.main_target import load_main_target
from server.retarget.motion_io import load_motion
try:
    from server.retarget.robot_runtime_definition import (
        BodyPointDefinition,
        load_robot_runtime_definition_for_config,
    )
except ModuleNotFoundError:  # Direct execution from server/retarget.
    from robot_runtime_definition import (
        BodyPointDefinition,
        load_robot_runtime_definition_for_config,
    )


def _runtime_definition(cfg: dict):
    repository_root = Path(__file__).resolve().parents[2]
    return load_robot_runtime_definition_for_config(repository_root, cfg)


def _body_point_from_configuration(
    configuration, point: BodyPointDefinition
) -> np.ndarray:
    transform = configuration.get_transform_frame_to_world(point.body_name, "body")
    return (
        np.asarray(transform.translation(), dtype=np.float64)
        + transform.rotation().as_matrix()
        @ np.asarray(point.local_position, dtype=np.float64)
    )
from server.retarget.foot_support import load_foot_support_definition
from server.retarget.position_targets import (
    BodyPointPositionTask,
    load_position_target_table,
)


@dataclass
class MainPreprocessing:
    model: Any
    rows: list[dict]
    calibration_summary: dict
    primary_motion: dict
    pelvis_reference: BodyPointDefinition
    pelvis_targets_z: np.ndarray
    sole_targets_xyz: dict[str, np.ndarray]
    contact_geometry: dict
    scale_common: float
    scale_left: float
    scale_right: float
    scale_rmse_m: float
    scale_r2: float
    meva_foot_z_at_ground_m: float
    mapping_offsets: dict[str, np.ndarray]
    mapping_offset_path: Path


@dataclass
class MainIKPreparation:
    """Solver inputs built from target NPZ + the existing Main UI config."""
    model: Any
    initial_configuration: Any
    pelvis_reference: BodyPointDefinition
    solver_frame_specs: list[IKFrameSpec]
    solver_settings: SolverSettings
    diagnostic_keys: list[str]




def load_pickle(path: Path) -> dict:
    obj = load_motion(path)
    if not isinstance(obj, dict):
        raise TypeError(f"Expected dict in {path}, got {type(obj).__name__}")
    return obj



def sole_contact_targets(
    current_xyz: np.ndarray,
    used_gcp: float,
) -> tuple[np.ndarray, dict]:
    current_xyz = np.asarray(current_xyz, dtype=np.float64)
    if current_xyz.shape != (4, 3):
        raise ValueError(f"Expected four XYZ sole points, got {current_xyz.shape}")
    min_index = int(np.argmin(current_xyz[:, 2]))
    z_min = float(current_xyz[min_index, 2])
    z_safe = max(z_min, 0.0)
    z_target_min = (1.0 - float(used_gcp)) * z_safe
    delta_z = float(z_target_min - z_min)
    target_xyz = current_xyz.copy()
    target_xyz[:, 2] += delta_z
    return target_xyz, {
        "min_index": min_index,
        "z_min": z_min,
        "z_safe": z_safe,
        "strength": float(used_gcp),
        "delta_z": delta_z,
        "z_target_min": float(target_xyz[min_index, 2]),
    }



def _support_state_and_used_gcp(
    *,
    left_corrected: float,
    right_corrected: float,
    left_angle_deg: float,
    right_angle_deg: float,
    flying_max_percent: float,
) -> tuple[SupportState, float, float]:
    if not all(np.isfinite(value) for value in (
        left_corrected, right_corrected, left_angle_deg, right_angle_deg
    )):
        raise ValueError("Support State inputs must be finite")
    left_used = float(left_corrected)
    right_used = float(right_corrected)
    left_main = left_angle_deg <= right_angle_deg
    left_contact = left_corrected == 1.0
    right_contact = right_corrected == 1.0
    if left_contact and right_contact:
        state = (
            SupportState.DOUBLE_LEFT_MAIN
            if left_main else SupportState.DOUBLE_RIGHT_MAIN
        )
    elif left_contact:
        state = SupportState.SINGLE_LEFT
    elif right_contact:
        state = SupportState.SINGLE_RIGHT
    elif flying_max_percent == 0.0:
        if left_main:
            left_used = 1.0
            state = SupportState.SINGLE_LEFT
        else:
            right_used = 1.0
            state = SupportState.SINGLE_RIGHT
    else:
        # Percentage adjustment for Flying max > 0 is intentionally deferred.
        state = SupportState.FLYING
    return state, left_used, right_used



def _sole_weights(raw: dict) -> dict[str, list[np.ndarray]]:
    result: dict[str, list[np.ndarray]] = {}
    for side in ("left", "right"):
        rows = raw.get(side, []) if isinstance(raw, dict) else []
        if len(rows) != 4:
            raise ValueError(f"{side} sole requires four position weight rows")
        result[side] = []
        for values in rows:
            weight = np.asarray(
                [values[axis] for axis in ("x", "y", "z")], dtype=float
            )
            if not np.all(np.isfinite(weight)) or np.any(weight < 0.0):
                raise ValueError("Sole position weights must be finite and non-negative")
            result[side].append(weight)
    return result


def _generic_position_weights(raw: Any) -> dict[tuple[str, str], np.ndarray]:
    """Read point-resolved XYZ weights for non-Foot Common IK targets.

    Foot support points remain controlled by the existing Main UI
    ``sole_position_weights``.  Additional Post/feature targets are resolved by
    their canonical ``(body, point)`` key.
    """
    if raw is None:
        return {}
    if not isinstance(raw, list):
        raise ValueError("position_target_weights must be an array")
    result: dict[tuple[str, str], np.ndarray] = {}
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("Each position_target_weights row must be an object")
        body = str(row.get("body") or "").strip()
        point = str(row.get("point") or "").strip()
        if not body or not point:
            raise ValueError("position_target_weights requires body and point")
        key = (body, point)
        if key in result:
            raise ValueError(
                f"Duplicate position_target_weights row for {body}:{point}"
            )
        try:
            weight = np.asarray([row[axis] for axis in ("x", "y", "z")], dtype=float)
        except KeyError as exc:
            raise ValueError(
                f"position_target_weights for {body}:{point} requires x/y/z"
            ) from exc
        if not np.all(np.isfinite(weight)) or np.any(weight < 0.0):
            raise ValueError(
                f"position_target_weights for {body}:{point} must be finite and non-negative"
            )
        result[key] = weight
    return result


def prepare_main_preprocessing(
    *,
    config_path: Path,
    primary_pkl: Path,
    primary_target_npz: Path | None,
    robot_xml: Path,
    cfg: dict,
    calibration_settings: CalibrationSettings,
    robot_foot_ground_height_m: float,
    flying_min_percent: float,
    flying_max_percent: float,
    progress_callback: Callable[[int, int, int], None] | None = None,
) -> MainPreprocessing:
    """Prepare Main calibration/context before solver-facing target generation.

    This stage may inspect Primary motion, GCP inputs, scale fitting, and Robot
    geometry.  It deliberately does not build Mink tasks or solver frame specs.
    Those are built later from ``main_target.npz`` + the existing UI config.
    """
    primary = load_pickle(primary_pkl)
    rows, summary, contact_geometry = analyze_main_calibration(
        primary_motion=primary,
        meva_csv=None,
        primary_target_npz=primary_target_npz,
        robot_xml=robot_xml,
        settings=calibration_settings,
        config=cfg,
        progress_callback=progress_callback,
    )
    if not (
        np.isfinite(flying_min_percent)
        and np.isfinite(flying_max_percent)
        and 0.0 <= flying_min_percent <= flying_max_percent <= 100.0
    ):
        raise ValueError("Flying percentages require 0 <= min <= max <= 100")
    fps = float(primary.get("fps", cfg.get("source", {}).get("sampling_rate_hz", 100.0)))
    left_raw = np.asarray([
        float(row["Left_selected_GCP_raw"]) for row in rows
    ])
    right_raw = np.asarray([
        float(row["Right_selected_GCP_raw"]) for row in rows
    ])
    left_smoothed, left_corrected, _ = preprocess_gcp(
        left_raw,
        sampling_rate_hz=fps,
        smoothing_ms=calibration_settings.gcp_smoothing_ms,
        min_offset=calibration_settings.gcp_min_offset,
        max_offset=calibration_settings.gcp_max_offset,
        power_number=calibration_settings.gcp_power_number,
    )
    right_smoothed, right_corrected, _ = preprocess_gcp(
        right_raw,
        sampling_rate_hz=fps,
        smoothing_ms=calibration_settings.gcp_smoothing_ms,
        min_offset=calibration_settings.gcp_min_offset,
        max_offset=calibration_settings.gcp_max_offset,
        power_number=calibration_settings.gcp_power_number,
    )
    for index, row in enumerate(rows):
        row["Left_selected_GCP_raw"] = float(left_raw[index])
        row["Right_selected_GCP_raw"] = float(right_raw[index])
        row["Left_selected_GCP_smoothed"] = float(left_smoothed[index])
        row["Right_selected_GCP_smoothed"] = float(right_smoothed[index])
        row["Left_selected_GCP_corrected"] = float(left_corrected[index])
        row["Right_selected_GCP_corrected"] = float(right_corrected[index])
    primary_metadata = dict(primary.get("metadata", {}))
    postprocess = dict(primary_metadata.get("primary_postprocess", {}))
    saved_scale = dict(
        dict(primary_metadata.get(
            "primary_post_diagnostics",
            primary_metadata.get("main_input_diagnostics", {}),
        )).get(
            "pelvis_foot_scale_g", {}
        )
    )
    post_root_key = (
        "primary_post_root_pos" if "primary_post_root_pos" in primary
        else "main_input_root_pos"
    )
    post_targets_key = (
        "primary_post_pelvis_targets_z"
        if "primary_post_pelvis_targets_z" in primary
        else "main_input_pelvis_targets_z"
    )
    post_shifts_key = (
        "primary_post_pelvis_shifts_z"
        if "primary_post_pelvis_shifts_z" in primary
        else "main_input_pelvis_shifts_z"
    )
    has_primary_postprocess = bool(primary_metadata.get("canonical_motion_npz")) or (
        post_root_key in primary
        and post_targets_key in primary
        and post_shifts_key in primary
        and bool(postprocess.get("completed", False))
    )
    primary_root_shift_applied = bool(
        primary_metadata.get("canonical_motion_npz")
        or (has_primary_postprocess and postprocess.get("root_pos_shift_applied", False))
    )
    meva_ground = float(
        postprocess.get(
            "meva_ground_reference_hM_m",
            summary["meva_foot_z_at_ground_m"],
        )
    )
    if not np.isfinite(meva_ground):
        raise RuntimeError("MEVA Foot-to-ground offset is unavailable")
    scale_common = float(saved_scale.get("common", summary["scale_common"]["scale"]))
    scale_left = float(saved_scale.get("left", summary["scale_left"]["scale"]))
    scale_right = float(saved_scale.get("right", summary["scale_right"]["scale"]))
    scale_rmse = float(summary["scale_common"]["rmse_m"])
    scale_r2 = float(summary["scale_common"]["r2"])

    root_pos = np.asarray(primary["root_pos"], dtype=np.float64)
    if len(root_pos) != len(rows):
        raise ValueError("Calibration row count does not match Primary frame count")
    if has_primary_postprocess and not primary_metadata.get("canonical_motion_npz"):
        pelvis_targets = np.asarray(primary[post_targets_key], dtype=np.float64).copy()
        if primary_root_shift_applied:
            out_root_pos = root_pos.copy()
            shifts = np.zeros(len(rows), dtype=np.float64)
        else:
            out_root_pos = np.asarray(primary[post_root_key], dtype=np.float64).copy()
            shifts = np.asarray(primary[post_shifts_key], dtype=np.float64).copy()
        if any(values.shape != (len(rows),) for values in (shifts, pelvis_targets)):
            raise ValueError("Primary Main-input Pelvis arrays do not match frame count")
        if out_root_pos.shape != root_pos.shape:
            raise ValueError("Primary main_input_root_pos shape does not match root_pos")
    else:
        out_root_pos = root_pos.copy()
        shifts = np.empty(len(rows), dtype=np.float64)
        pelvis_targets = np.empty(len(rows), dtype=np.float64)
    sole_targets = {
        "left": np.empty_like(contact_geometry["left"]["xyz"]),
        "right": np.empty_like(contact_geometry["right"]["xyz"]),
    }

    for i, row in enumerate(rows):
        if primary_root_shift_applied:
            # Ground preprocessing must not translate the Robot again.  Main
            # preserves the Pelvis height already stored in final Primary.
            pelvis_target = float(row["Primary_Pelvis_z"])
            pelvis_targets[i] = pelvis_target
            shift = 0.0
        elif has_primary_postprocess:
            pelvis_target = float(pelvis_targets[i])
            shift = float(shifts[i])
        else:
            pelvis_target = (
                robot_foot_ground_height_m
                + scale_common * (float(row["MEVA_Pelvis_z"]) - meva_ground)
            )
            shift = pelvis_target - float(row["Primary_Pelvis_z"])
            pelvis_targets[i] = pelvis_target
            shifts[i] = shift
            out_root_pos[i, 2] += shift
        row["G1_Pelvis_z_target_ground_corrected"] = pelvis_target
        row["G1_global_z_shift_to_Pelvis_target"] = shift
        row["G1_Pelvis_z_initial_after_shift"] = float(out_root_pos[i, 2])

        state, left_used, right_used = _support_state_and_used_gcp(
            left_corrected=float(row["Left_selected_GCP_corrected"]),
            right_corrected=float(row["Right_selected_GCP_corrected"]),
            left_angle_deg=float(row["MEVA_Left_Pelvis_to_Foot_vertical_angle_deg"]),
            right_angle_deg=float(row["MEVA_Right_Pelvis_to_Foot_vertical_angle_deg"]),
            flying_max_percent=float(flying_max_percent),
        )
        row["Left_corrected_GCP"] = float(row["Left_selected_GCP_corrected"])
        row["Right_corrected_GCP"] = float(row["Right_selected_GCP_corrected"])
        row["Left_used_GCP"] = left_used
        row["Right_used_GCP"] = right_used
        row["Support_State"] = int(state)

        for side, title in (("left", "Left"), ("right", "Right")):
            base_xyz = np.asarray(
                contact_geometry[side]["xyz"][i], dtype=np.float64
            ).copy()
            if not primary_root_shift_applied:
                base_xyz[:, 2] += shift
            used_gcp = left_used if side == "left" else right_used
            target_xyz, diag = sole_contact_targets(
                base_xyz,
                used_gcp,
            )
            sole_targets[side][i] = target_xyz
            min_index = int(diag["min_index"])
            row[f"G1_{title}Foot_z_base"] = float(row[f"Primary_{title}Foot_z"])
            for geom_index in range(4):
                row[f"{title}_contact_GEOM_{geom_index + 1}_current_z"] = float(
                    base_xyz[geom_index, 2]
                )
                row[f"{title}_contact_GEOM_{geom_index + 1}_base_z"] = float(
                    base_xyz[geom_index, 2]
                )
            row[f"{title}_minimum_GEOM_z_base"] = diag["z_min"]
            row[f"{title}_selected_GEOM_name"] = (
                contact_geometry[side]["display_names"][min_index]
            )
            row[f"{title}_ground_contact_height_weight_H"] = 1.0
            row[f"{title}_ground_contact_correction_strength_a"] = diag["strength"]
            row[f"{title}_ground_contact_delta_z"] = diag["delta_z"]
            row[f"{title}_minimum_GEOM_z_target"] = diag["z_target_min"]
            for geom_index in range(4):
                row[f"{title}_contact_GEOM_{geom_index + 1}_target_z"] = float(
                    target_xyz[geom_index, 2]
                )

    if flying_max_percent == 0.0 and any(
        SupportState(int(row["Support_State"])) is SupportState.FLYING
        for row in rows
    ):
        raise AssertionError("Flying max 0 must not leave FLYING in Main input")

    mapping_offsets, mapping_offset_path, _ = load_approved_offsets(config_path)
    runtime_definition = _runtime_definition(cfg)
    model = runtime_definition.model
    pelvis_reference = runtime_definition.pelvis_reference

    return MainPreprocessing(
        model=model,
        rows=rows,
        calibration_summary=summary,
        primary_motion=primary,
        pelvis_reference=pelvis_reference,
        pelvis_targets_z=pelvis_targets,
        sole_targets_xyz=sole_targets,
        contact_geometry=contact_geometry,
        scale_common=scale_common,
        scale_left=scale_left,
        scale_right=scale_right,
        scale_rmse_m=scale_rmse,
        scale_r2=scale_r2,
        meva_foot_z_at_ground_m=meva_ground,
        mapping_offsets={
            str(link): np.asarray(value, dtype=float).copy()
            for link, value in mapping_offsets.items()
        },
        mapping_offset_path=mapping_offset_path,
    )


def prepare_main_ik_from_target(
    *,
    main_target_npz: Path,
    cfg: dict,
) -> MainIKPreparation:
    """Build Main solver frames from the canonical target NPZ + Main UI config.

    Main preprocessing is responsible for producing ``initial_qpos`` and all
    per-frame targets.  The IK preparation stage no longer reopens Primary
    motion or recomputes Foot target coordinates.
    """
    target = load_main_target(main_target_npz)
    n = len(np.asarray(target["frame"]))
    target_fps = float(np.asarray(target["target_fps"]).item())
    runtime_definition = _runtime_definition(cfg)
    model = runtime_definition.model
    pelvis_reference = runtime_definition.pelvis_reference
    pelvis_link = pelvis_reference.body_name
    initial_qpos = np.asarray(target["initial_qpos"], dtype=np.float64)
    if initial_qpos.shape != (n, model.nq):
        raise ValueError(
            "Main target initial_qpos does not match the configured Robot model"
        )

    saved_body = str(np.asarray(target["pelvis_reference_body"]).item())
    saved_local = np.asarray(target["pelvis_reference_local_position"], dtype=float)
    if saved_body != pelvis_link or not np.allclose(
        saved_local, pelvis_reference.local_position, atol=1e-12
    ):
        raise ValueError("Main target Pelvis Reference does not match Robot manifest")

    lm_damping = float(cfg["solver"]["task_lm_damping"])
    main_cfg = dict(cfg.get("main", {}))
    height_cfg = dict(main_cfg.get("ground_contact_height_correction", {}))
    weights = _sole_weights(height_cfg.get("sole_position_weights", {}))

    mappings = list(cfg.get("mappings", []))
    link_names = [str(value) for value in target["link_names"]]
    config_link_names = [str(mapping["target_link"]) for mapping in mappings]
    if link_names != config_link_names:
        raise ValueError("Main target Mapping link order does not match Main config")
    modes = [str(value) for value in target["link_orientation_mode"]]
    config_modes = [str(mapping.get("orientation_mode", "full")) for mapping in mappings]
    if modes != config_modes:
        raise ValueError("Main target Mapping modes do not match Main config")

    mapping_tasks: dict[str, mink.Task] = {}
    for link_index, mapping in enumerate(mappings):
        link = str(mapping["target_link"])
        mode = modes[link_index]
        orientation_cost = float(mapping["orientation_weight"])
        if mode == "full":
            mapping_tasks[link] = mink.FrameTask(
                link,
                "body",
                position_cost=(
                    float(cfg["root"]["position_cost"])
                    if link == pelvis_link else 0.0
                ),
                orientation_cost=orientation_cost,
                gain=1.0,
                lm_damping=lm_damping,
            )
        else:
            mapping_tasks[link] = mink.AxisAlignTask(
                frame_name=link,
                frame_type="body",
                axis=np.asarray(target["link_axis_local"][link_index], dtype=float),
                cost=orientation_cost,
            )
    pelvis_mapping_is_full = (
        pelvis_link in mapping_tasks
        and modes[link_names.index(pelvis_link)] == "full"
    )
    if (
        np.any(np.asarray(pelvis_reference.local_position, dtype=float))
        and not pelvis_mapping_is_full
    ):
        raise ValueError(
            "A non-origin Pelvis Reference requires a Full orientation Mapping "
            f"on its body ({pelvis_link})"
        )
    pelvis_position_task = None
    if not pelvis_mapping_is_full:
        pelvis_position_task = mink.FrameTask(
            pelvis_link,
            "body",
            position_cost=float(cfg["root"]["position_cost"]),
            orientation_cost=0.0,
            gain=1.0,
            lm_damping=lm_damping,
        )

    support_definition = load_foot_support_definition(model, cfg)
    if support_definition is None:
        raise ValueError("Main IK requires Robot Foot support metadata")
    spatial_cfg = dict(cfg.get("spatial_constraints", {}).get(
        "pelvis_foot_direction", {}
    ))
    spatial_tasks: dict[str, RelativeDirectionTask] = {}
    spatial_gain = float(spatial_cfg.get(
        "gain", DEFAULT_RELATIVE_DIRECTION_GAIN,
    ))
    if not np.isfinite(spatial_gain) or not 0.0 < spatial_gain <= 1.0:
        raise ValueError(
            "spatial_constraints.pelvis_foot_direction.gain must be in (0, 1]"
        )
    if bool(spatial_cfg.get("enabled", False)):
        for side in ("left", "right"):
            cost = float(spatial_cfg.get(f"{side}_cost", 0.0))
            if cost > 0.0:
                spatial_tasks[side] = RelativeDirectionTask(
                    pelvis_link,
                    support_definition.sides[side].body_name,
                    cost=cost,
                    gain=spatial_gain,
                    lm_damping=lm_damping,
                    from_local_position=np.asarray(
                        pelvis_reference.local_position, dtype=float
                    ),
                )

    # Canonical world-XYZ targets are Robot-independent body/point records.
    # The existing Main UI Config remains authoritative for XYZ weights.
    position_table = load_position_target_table(target, expected_frames=n)
    actual_index = position_table.index_by_key()
    generic_weights = _generic_position_weights(cfg.get("position_target_weights", []))

    # Resolve the eight canonical Foot support targets by key, not by table
    # length/order.  Post is allowed to append additional generic position
    # targets to the same Common IK artifact.
    foot_keys: set[tuple[str, str]] = set()
    position_weights: list[np.ndarray | None] = [None] * position_table.target_count
    position_labels: list[str] = [
        f"position_target_{index + 1}_active_position_m"
        for index in range(position_table.target_count)
    ]
    for side in ("left", "right"):
        support_side = support_definition.sides[side]
        for point_index, point_name in enumerate(support_side.names):
            key = (support_side.body_name, str(point_name))
            foot_keys.add(key)
            if key not in actual_index:
                raise ValueError(
                    f"Target is missing canonical {side} Foot support point: {key}"
                )
            target_index = actual_index[key]
            definition = position_table.definitions[target_index]
            expected_local = np.asarray(
                support_side.local_positions[point_index], dtype=np.float64
            )
            if not np.allclose(
                definition.local_position, expected_local, atol=1e-12
            ):
                raise ValueError(
                    "Target position local coordinates do not match Robot Foot manifest"
                )
            position_weights[target_index] = weights[side][point_index]
            position_labels[target_index] = (
                f"{side}_sole_{point_index + 1}_active_position_m"
            )

    # Every non-Foot canonical target must have an explicit point-resolved
    # Config weight row.  No implicit zero-weight target is permitted.
    for target_index, definition in enumerate(position_table.definitions):
        if definition.key in foot_keys:
            continue
        weight = generic_weights.get(definition.key)
        if weight is None:
            raise ValueError(
                "No Config XYZ weight is defined for position target "
                f"{definition.body_name}:{definition.point_name}"
            )
        position_weights[target_index] = weight
        position_labels[target_index] = (
            f"position_{definition.body_name}_{definition.point_name}_active_position_m"
        )

    if any(weight is None for weight in position_weights):
        raise RuntimeError("Internal error while resolving Common IK position weights")
    resolved_position_weights = [
        np.asarray(weight, dtype=float) for weight in position_weights if weight is not None
    ]

    position_tasks: list[BodyPointPositionTask] = []
    for definition, weight in zip(position_table.definitions, resolved_position_weights):
        position_tasks.append(BodyPointPositionTask(
            model,
            body_name=definition.body_name,
            point_name=definition.point_name,
            local_position=definition.local_position,
            cost=weight,
            gain=1.0,
            lm_damping=lm_damping,
        ))

    source_frames = np.asarray(target["source_frame_nearest"], dtype=np.int64)
    frame_specs: list[IKFrameSpec] = []
    for frame_index in range(n):
        source_frame = int(source_frames[frame_index])

        def prepare_frame(configuration, frame_index=frame_index, source_frame=source_frame):
            tasks: list[mink.Task] = []
            target_axes: dict[str, np.ndarray] = {}
            diagnostics: list[IKDiagnosticTarget] = []
            for link_index, mapping in enumerate(mappings):
                link = str(mapping["target_link"])
                mode = modes[link_index]
                q_target = np.asarray(
                    target["link_target_quat"][frame_index, link_index], dtype=float
                )
                task = mapping_tasks[link]
                if mode == "full":
                    translation = (
                        np.asarray(target["pelvis_target_xyz"][frame_index], dtype=float)
                        if link == pelvis_link
                        else configuration.get_transform_frame_to_world(
                            link, "body"
                        ).translation()
                    )
                    task.set_target(mink.SE3.from_rotation_and_translation(
                        mink.SO3(wxyz=q_target), translation
                    ))
                else:
                    target_axis = quat_rotate_vec(
                        q_target,
                        np.asarray(target["link_axis_local"][link_index], dtype=float),
                    )
                    target_axes[link] = target_axis
                    task.set_target(target_axis)
                tasks.append(task)

                def measure_orientation(
                    current, link=link, mode=mode, link_index=link_index,
                    q_target=q_target, target_axis=target_axes.get(link),
                ):
                    actual_q = current.get_transform_frame_to_world(
                        link, "body"
                    ).rotation().wxyz
                    if mode == "axis":
                        actual_axis = quat_rotate_vec(
                            actual_q,
                            np.asarray(target["link_axis_local"][link_index], dtype=float),
                        )
                        return axis_angle_deg(target_axis, actual_axis)
                    return quat_angle_deg(q_target, actual_q)

                diagnostics.append(IKDiagnosticTarget(
                    key=link,
                    metadata={
                        "source_frame": source_frame,
                        "target": "Primary FK orientation in main_target.npz",
                        "orientation_mode": mode,
                    },
                    measure=measure_orientation,
                ))

            if pelvis_position_task is not None:
                pelvis_position_task.set_target(
                    mink.SE3.from_rotation_and_translation(
                        configuration.get_transform_frame_to_world(
                            pelvis_link, "body"
                        ).rotation(),
                        np.asarray(target["pelvis_target_xyz"][frame_index], dtype=float),
                    )
                )
                tasks.append(pelvis_position_task)

            for side, task in spatial_tasks.items():
                task.set_target(target[f"{side}_pelvis_to_foot_direction"][frame_index])
                tasks.append(task)

            diagnostics = [IKDiagnosticTarget(
                key="pelvis_position_m",
                metadata={"source_frame": source_frame, "target": "main_target_npz"},
                measure=lambda current, frame_index=frame_index: float(np.max(np.abs(
                    _body_point_from_configuration(current, pelvis_reference)
                    - target["pelvis_reference_target_xyz"][frame_index]
                ))),
            )] + diagnostics

            for target_index, (task, weight, diagnostic_key) in enumerate(zip(
                position_tasks, resolved_position_weights, position_labels
            )):
                active_axes = np.asarray(weight, dtype=float) > 0.0
                if np.any(active_axes):
                    task.set_target(position_table.xyz[frame_index, target_index])
                    tasks.append(task)

                def measure_position(
                    current,
                    task=task,
                    active_axes=active_axes,
                    frame_index=frame_index,
                    target_index=target_index,
                ):
                    if not np.any(active_axes):
                        return 0.0
                    error = (
                        task.world_position(current)
                        - position_table.xyz[frame_index, target_index]
                    )
                    return float(np.max(np.abs(error[active_axes])))

                diagnostics.append(IKDiagnosticTarget(
                    key=diagnostic_key,
                    metadata={
                        "source_frame": source_frame,
                        "target": "target_npz_xyz",
                        "body": task.body_name,
                        "point": task.point_name,
                        "active_axes": [
                            axis for axis, enabled in zip("xyz", active_axes) if enabled
                        ],
                    },
                    measure=measure_position,
                ))
            return PreparedIKFrame(tasks=tasks, diagnostics=diagnostics)

        frame_specs.append(IKFrameSpec(
            source_frame=source_frame,
            prepare=prepare_frame,
            initial_q=initial_qpos[frame_index].copy(),
        ))
    diagnostic_keys = config_link_names + ["pelvis_position_m"] + position_labels
    settings = build_solver_settings(
        model=model,
        cfg=cfg,
        output_frame_dt_s=1.0 / target_fps,
        iteration_diagnostics=False,
    )
    return MainIKPreparation(
        model=model,
        initial_configuration=mink.Configuration(model, q=initial_qpos[0]),
        pelvis_reference=pelvis_reference,
        solver_frame_specs=frame_specs,
        solver_settings=settings,
        diagnostic_keys=diagnostic_keys,
    )

def apply_main_ik_result(
    preparation: MainPreprocessing, result: IKSequenceResult
) -> dict:
    """Convert Common IK qpos to the in-memory motion representation."""
    primary = preparation.primary_motion
    output = deepcopy(primary)
    order = str(primary.get("metadata", {}).get("root_rot_order", "xyzw"))
    root_pos = []
    root_rot = []
    dof_pos = []
    data = mujoco.MjData(preparation.model)
    for frame_index, q in enumerate(result.qpos):
        pos, rot, dof = extract_output(preparation.model, q, order)
        root_pos.append(pos)
        root_rot.append(rot)
        dof_pos.append(dof)
        data.qpos[:] = q
        mujoco.mj_forward(preparation.model, data)
        row = preparation.rows[frame_index]
        pelvis_actual_z = float(
            preparation.pelvis_reference.world_position(
                preparation.model, data
            )[2]
        )
        row["G1_Pelvis_z_after_IK"] = pelvis_actual_z
        row["Pelvis_z_target_error_after_IK"] = (
            pelvis_actual_z - float(preparation.pelvis_targets_z[frame_index])
        )
        for side, title in (("left", "Left"), ("right", "Right")):
            geometry = preparation.contact_geometry[side]
            rotation = np.asarray(
                data.xmat[int(geometry["body_id"])], dtype=float
            ).reshape(3, 3)
            origin = np.asarray(data.xpos[int(geometry["body_id"])], dtype=float)
            positions = origin[None, :] + np.asarray(
                geometry["local_positions"], dtype=float
            ) @ rotation.T
            actual_z = positions[:, 2]
            target_z = preparation.sole_targets_xyz[side][frame_index, :, 2]
            for geom_index in range(4):
                row[f"{title}_contact_GEOM_{geom_index + 1}_z_after_IK"] = float(
                    actual_z[geom_index]
                )
                row[f"{title}_contact_GEOM_{geom_index + 1}_z_error_after_IK"] = float(
                    actual_z[geom_index] - target_z[geom_index]
                )
            row[f"{title}_minimum_GEOM_z_after_IK"] = float(np.min(actual_z))
        diag = result.diagnostics[frame_index]
        row["Main_IK_iterations_used"] = int(diag[3])
        row["Main_IK_converged"] = bool(diag[4])
        row["Main_IK_final_max_joint_delta_deg"] = float(diag[5])

    output["root_pos"] = np.asarray(root_pos)
    output["root_rot"] = np.asarray(root_rot)
    output["dof_pos"] = np.asarray(dof_pos)
    return output
