# -*- coding: utf-8 -*-
"""Primary retarget flow: prepare targets, solve with common IK, write outputs."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import traceback
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from server.retarget.ik_solver import (
    IKSequenceFailure,
    IKSequenceResult,
    extract_output,
    hinge_info,
    solve_ik_sequence,
)
from server.retarget.main_calibration import CalibrationSettings
from server.retarget.main_input_diagnostics import (
    build_primary_post_diagnostics,
    write_primary_post_diagnostics,
)
from server.retarget.motion_io import canonical_motion, save_motion_npz
from server.retarget.primary_prepare import prepare_primary
from server.retarget.primary_target import build_primary_target, load_primary_target
from server.retarget.primary_viewer import write_primary_viewer
from server.retarget.validation_data import write_stage_validation_artifacts


PRIMARY_CHECKPOINT_SOLVER_REVISION = "primary-nonlinear-task-gains-v1"


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def _target_content_sha256(path: Path) -> str:
    """Hash NPZ array contents without depending on ZIP timestamps."""
    digest = hashlib.sha256()
    with np.load(path, allow_pickle=False) as archive:
        for name in sorted(archive.files):
            value = np.ascontiguousarray(archive[name])
            digest.update(name.encode("utf-8"))
            digest.update(value.dtype.str.encode("ascii"))
            digest.update(np.asarray(value.shape, dtype=np.int64).tobytes())
            digest.update(value.tobytes(order="C"))
    return digest.hexdigest()


def _checkpoint_config_sha256(cfg: dict) -> str:
    stable = json.loads(json.dumps(cfg))
    stable.pop("run_status", None)
    output = stable.get("output")
    if isinstance(output, dict):
        output.pop("overwrite_existing", None)
    encoded = json.dumps(
        stable, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _write_primary_checkpoint(
    path: Path, *, cfg: dict, target_sha256: str, completed: int,
    result: IKSequenceResult,
) -> None:
    keys = list(result.diagnostic_values_by_key)
    values = np.column_stack([
        np.asarray(result.diagnostic_values_by_key[key], dtype=np.float64)
        for key in keys
    ]) if keys else np.empty((completed, 0), dtype=np.float64)
    collision = list(result.collision_backtracking_rows)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as stream:
        np.savez_compressed(
            stream,
            schema_version=np.asarray("1.0"),
            solver_revision=np.asarray(PRIMARY_CHECKPOINT_SOLVER_REVISION),
            completed=np.asarray(completed, dtype=np.int32),
            config_sha256=np.asarray(_checkpoint_config_sha256(cfg)),
            target_sha256=np.asarray(target_sha256),
            qpos=np.asarray(result.qpos, dtype=np.float64),
            diagnostics=np.asarray(result.diagnostics, dtype=np.float64),
            diagnostic_keys=np.asarray(keys, dtype=np.str_),
            diagnostic_values=values,
            collision_was_blocked=np.asarray([
                bool(row.get("was_blocked", False)) for row in collision
            ], dtype=np.uint8),
            collision_blocked=np.asarray([
                bool(row.get("collision_blocked", False)) for row in collision
            ], dtype=np.uint8),
            collision_blocked_iterations=np.asarray([
                int(row.get("blocked_iterations", 0)) for row in collision
            ], dtype=np.int32),
            collision_final_step_scale=np.asarray([
                float(row.get("final_step_scale", 1.0)) for row in collision
            ], dtype=np.float64),
            collision_final_gain=np.asarray([
                float(row.get("final_gain", 0.0)) for row in collision
            ], dtype=np.float64),
            collision_final_max_joint_delta_deg=np.asarray([
                float(row.get("final_max_joint_delta_deg", 0.0))
                for row in collision
            ], dtype=np.float64),
            collision_final_max_target_error=np.asarray([
                float(row.get("final_max_target_error", 0.0))
                for row in collision
            ], dtype=np.float64),
        )
    os.replace(temporary, path)


def _load_primary_checkpoint(
    path: Path, *, cfg: dict, target_sha256: str, diagnostic_keys: list[str],
    frame_count: int,
) -> IKSequenceResult | None:
    if not path.is_file():
        return None
    try:
        with np.load(path, allow_pickle=False) as archive:
            if str(archive["solver_revision"].item()) != PRIMARY_CHECKPOINT_SOLVER_REVISION:
                print(
                    "Primary checkpoint ignored: solver implementation changed",
                    flush=True,
                )
                return None
            if str(archive["config_sha256"].item()) != _checkpoint_config_sha256(cfg):
                print("Primary checkpoint ignored: Config changed", flush=True)
                return None
            if str(archive["target_sha256"].item()) != target_sha256:
                print("Primary checkpoint ignored: target changed", flush=True)
                return None
            completed = int(archive["completed"].item())
            qpos = np.asarray(archive["qpos"], dtype=np.float64)
            diagnostics = np.asarray(archive["diagnostics"], dtype=np.float64)
            stored_keys = [str(value) for value in archive["diagnostic_keys"].tolist()]
            values = np.asarray(archive["diagnostic_values"], dtype=np.float64)
            if (
                completed <= 0 or completed > frame_count
                or qpos.shape[0] != completed
                or diagnostics.shape != (completed, 6)
                or stored_keys != list(diagnostic_keys)
                or values.shape != (completed, len(stored_keys))
            ):
                raise ValueError("checkpoint arrays have inconsistent shapes")
            collision_arrays = {
                name: np.asarray(archive[name])
                for name in (
                    "collision_was_blocked", "collision_blocked",
                    "collision_blocked_iterations", "collision_final_step_scale",
                    "collision_final_gain", "collision_final_max_joint_delta_deg",
                    "collision_final_max_target_error",
                )
            }
            if any(len(value) != completed for value in collision_arrays.values()):
                raise ValueError("checkpoint collision arrays have inconsistent lengths")
    except (OSError, KeyError, ValueError) as exc:
        print(f"Primary checkpoint ignored: {type(exc).__name__}: {exc}", flush=True)
        return None
    collision_rows = [{
        "output_frame": index,
        "source_frame": int(diagnostics[index, 0]),
        "was_blocked": bool(collision_arrays["collision_was_blocked"][index]),
        "collision_blocked": bool(collision_arrays["collision_blocked"][index]),
        "blocked_iterations": int(collision_arrays["collision_blocked_iterations"][index]),
        "final_step_scale": float(collision_arrays["collision_final_step_scale"][index]),
        "final_gain": float(collision_arrays["collision_final_gain"][index]),
        "final_max_joint_delta_deg": float(
            collision_arrays["collision_final_max_joint_delta_deg"][index]
        ),
        "final_max_target_error": float(
            collision_arrays["collision_final_max_target_error"][index]
        ),
        "blocking_pairs": [],
    } for index in range(completed)]
    print(f"Primary checkpoint: resuming at {completed} / {frame_count}", flush=True)
    return IKSequenceResult(
        qpos=qpos,
        diagnostics=[tuple(row) for row in diagnostics.tolist()],
        diagnostic_rows=[],
        diagnostic_values_by_key={
            key: values[:, index].tolist()
            for index, key in enumerate(stored_keys)
        },
        iteration_diagnostic_values=None,
        iteration_joint_deltas=None,
        iteration_joint_delta_rows=None,
        acceleration_soft_limit_rows=None,
        diagnostic_hinges=None,
        collision_backtracking_rows=collision_rows,
    )


def repo_root_from(path: Path):
    for candidate in [path.parent, *path.parents]:
        if (candidate / "server").exists() and (candidate / "workspace").exists():
            return candidate
    raise FileNotFoundError("repo root not found")


def next_run_dir(robot_dir: Path, setting: str, overwrite_existing: bool = False):
    if setting != "auto":
        path = robot_dir / setting
        if path.exists():
            if not overwrite_existing:
                raise FileExistsError(f"Retarget run already exists: {path}")
            shutil.rmtree(path)
        path.mkdir(parents=True, exist_ok=False)
        return path
    prefix = datetime.now().strftime("%y%m%d")
    vals = []
    for path in robot_dir.iterdir():
        match = re.fullmatch(prefix + r"(\d{4})", path.name)
        if path.is_dir() and match:
            vals.append(int(match.group(1)))
    path = robot_dir / f"{prefix}{(max(vals) + 1 if vals else 1):04d}"
    path.mkdir()
    return path


def _write_iteration_diagnostics(run, cfg, result):
    iteration_residuals = result.iteration_diagnostic_values
    if iteration_residuals is None:
        return
    mapped_links = [mapping["target_link"] for mapping in cfg["mappings"]]
    path = run / "iteration_orientation_residual_summary.csv"
    fieldnames = (
        ["iteration", "frames_reaching_iteration"]
        + [f"{link}_mean_error_deg" for link in mapped_links]
        + [f"{link}_p95_error_deg" for link in mapped_links]
    )
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for iteration_index in sorted(iteration_residuals):
            frame_count = max(
                (len(iteration_residuals[iteration_index][link]) for link in mapped_links),
                default=0,
            )
            if frame_count == 0:
                continue
            row = {
                "iteration": int(iteration_index),
                "frames_reaching_iteration": int(frame_count),
            }
            for link in mapped_links:
                values = np.asarray(iteration_residuals[iteration_index][link], dtype=float)
                row[f"{link}_mean_error_deg"] = float(np.mean(values)) if len(values) else ""
                row[f"{link}_p95_error_deg"] = (
                    float(np.percentile(values, 95)) if len(values) else ""
                )
            writer.writerow(row)
    print("Iteration diagnostics:", path)

    joint_deltas = result.iteration_joint_deltas
    diagnostic_hinges = result.diagnostic_hinges
    if joint_deltas is None or diagnostic_hinges is None:
        return
    joint_names = [name for name, _ in diagnostic_hinges]
    summary_path = run / "iteration_joint_delta_summary.csv"
    raw_path = run / "iteration_joint_delta_by_frame.csv"
    joint_fields = (
        [
            "iteration", "frames_reaching_iteration",
            "all_joints_mean_abs_delta_deg", "all_joints_p95_abs_delta_deg",
            "all_joints_max_abs_delta_deg",
        ]
        + [f"{name}_mean_abs_delta_deg" for name in joint_names]
        + [f"{name}_p95_abs_delta_deg" for name in joint_names]
        + [f"{name}_max_abs_delta_deg" for name in joint_names]
    )
    with summary_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=joint_fields)
        writer.writeheader()
        for iteration_index in sorted(joint_deltas):
            frame_count = max(
                (len(joint_deltas[iteration_index][name]) for name in joint_names),
                default=0,
            )
            if frame_count == 0:
                continue
            row = {"iteration": int(iteration_index), "frames_reaching_iteration": int(frame_count)}
            all_abs = np.abs(np.concatenate([
                np.asarray(joint_deltas[iteration_index][name], dtype=float)
                for name in joint_names
            ]))
            row["all_joints_mean_abs_delta_deg"] = float(np.mean(all_abs)) if len(all_abs) else 0.0
            row["all_joints_p95_abs_delta_deg"] = float(np.percentile(all_abs, 95)) if len(all_abs) else 0.0
            row["all_joints_max_abs_delta_deg"] = float(np.max(all_abs)) if len(all_abs) else 0.0
            for name in joint_names:
                values = np.abs(np.asarray(joint_deltas[iteration_index][name], dtype=float))
                row[f"{name}_mean_abs_delta_deg"] = float(np.mean(values)) if len(values) else 0.0
                row[f"{name}_p95_abs_delta_deg"] = float(np.percentile(values, 95)) if len(values) else 0.0
                row[f"{name}_max_abs_delta_deg"] = float(np.max(values)) if len(values) else 0.0
            writer.writerow(row)
    with raw_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "source_frame", "iteration", "joint_name", "delta_deg", "abs_delta_deg"
        ])
        writer.writeheader()
        writer.writerows(result.iteration_joint_delta_rows or [])
    print("Joint delta summary :", summary_path)
    print("Joint delta by frame:", raw_path)

    acceleration_rows = result.acceleration_soft_limit_rows
    if acceleration_rows is not None:
        acceleration_path = run / "iteration_acceleration_soft_limit.csv"
        with acceleration_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=[
                "source_frame", "joint_name", "acceleration_limit_rad_s2",
                "actual_acceleration_rad_s2", "acceleration_ratio", "soft_weight",
            ])
            writer.writeheader()
            writer.writerows(acceleration_rows)
        print("Acceleration soft limit:", acceleration_path)


def _write_analytic_joint_target_diagnostics(run, preparation):
    profile = preparation.analytic_joint_target_profile
    path = run / "analytic_joint_targets.csv"
    joint_columns = {name: index for index, name in enumerate(profile.joint_names)}
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "frame", "source_frame", "detected_cluster_id", "joint_name",
            "analytic_target_deg", "target_enabled", "axial_joint_excluded",
            "selected_branch", "singularity_flag", "detection_reason",
            "axial_alignment_deg", "axis_sensitivity",
        ])
        writer.writeheader()
        for cluster_index, cluster in enumerate(profile.clusters):
            for frame in range(profile.target_rad.shape[0]):
                for local_index, joint_name in enumerate(cluster.joint_names):
                    column = joint_columns[joint_name]
                    enabled = bool(profile.target_enabled[frame, column])
                    writer.writerow({
                        "frame": frame,
                        "source_frame": preparation.source_frame_indices[frame],
                        "detected_cluster_id": cluster.cluster_id,
                        "joint_name": joint_name,
                        "analytic_target_deg": (
                            float(np.degrees(profile.target_rad[frame, column]))
                            if enabled else ""
                        ),
                        "target_enabled": int(enabled),
                        "axial_joint_excluded": int(
                            cluster.mapping_mode == "axis"
                            and local_index == cluster.axial_joint_index
                        ),
                        "selected_branch": int(
                            profile.selected_branch[frame, cluster_index]
                        ),
                        "singularity_flag": int(
                            profile.singularity_flag[frame, cluster_index]
                        ),
                        "detection_reason": cluster.detection_reason,
                        "axial_alignment_deg": cluster.axial_alignment_deg,
                        "axis_sensitivity": cluster.axial_sensitivity,
                    })
    print("Analytic Joint Targets:", path)


def _write_primary_outputs(*, config_path, cfg, preparation, result, iteration_diagnostics):
    roots, rots, dofs = [], [], []
    for q in result.qpos:
        pos, rot, dof = extract_output(
            preparation.model, q, cfg["output"]["root_rot_order"]
        )
        roots.append(pos)
        rots.append(rot)
        dofs.append(dof)

    print()
    print("Orientation residual summary (target vs solved Mink pose)")
    print("========================================================")
    print(
        f"{'Source segment':16s}  {'Target link':28s}  "
        f"{'Weight':>6s}  {'Mean':>9s}  {'P95':>9s}  {'Max':>9s}"
    )
    print(f"{'-'*16}  {'-'*28}  {'-'*6}  {'-'*9}  {'-'*9}  {'-'*9}")
    residual_summary = {}
    for mapping in cfg["mappings"]:
        link = mapping["target_link"]
        values = np.asarray(result.diagnostic_values_by_key[link], dtype=float)
        mean_deg = float(np.mean(values)) if len(values) else 0.0
        p95_deg = float(np.percentile(values, 95)) if len(values) else 0.0
        max_deg = float(np.max(values)) if len(values) else 0.0
        residual_summary[link] = {
            "source_segment": mapping["source_segment"],
            "orientation_weight": float(mapping["orientation_weight"]),
            "mean_error_deg": mean_deg,
            "p95_error_deg": p95_deg,
            "max_error_deg": max_deg,
        }
        print(
            f"{mapping['source_segment']:16s}  {link:28s}  "
            f"{float(mapping['orientation_weight']):6.2f}  "
            f"{mean_deg:9.3f}  {p95_deg:9.3f}  {max_deg:9.3f}"
        )
    print()

    run = next_run_dir(
        config_path.parent,
        cfg["output"]["run_id"],
        overwrite_existing=bool(cfg["output"].get("overwrite_existing", False)),
    )
    snapshot = dict(cfg)
    snapshot["schema_version"] = str(snapshot.get("schema_version") or "1.0")
    snapshot["name"] = str(
        snapshot.get("name") or snapshot.get("config_name") or config_path.stem
    )
    (run / f"{run.name}_primary_config.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    debug_artifacts = bool(
        iteration_diagnostics
        or cfg.get("output", {}).get("save_debug_artifacts", False)
    )
    if debug_artifacts:
        residual_rows = []
        for row in result.diagnostic_rows:
            converted = dict(row)
            converted["orientation_error_deg"] = converted.pop("value")
            residual_rows.append(converted)
        with (run / "orientation_residuals.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=[
                "source_frame", "source_segment", "target_link", "orientation_weight",
                "orientation_mode", "orientation_error_deg",
            ])
            writer.writeheader()
            writer.writerows(residual_rows)
        _write_iteration_diagnostics(run, cfg, result)

    resolved_offsets = {
        mapping["target_link"]: [
            float(x) for x in preparation.mapping_offsets[mapping["target_link"]]
        ]
        for mapping in cfg["mappings"]
    }
    settings = preparation.solver_settings
    out = {
        "root_pos": np.asarray(roots),
        "root_rot": np.asarray(rots),
        "dof_pos": np.asarray(dofs),
        "fps": float(preparation.target_fps),
        "source_frame_indices": np.asarray(preparation.source_frame_indices, dtype=np.int32),
        "source_frame_float": np.asarray(preparation.source_frame_float, dtype=np.float64),
        "time_s": np.asarray(preparation.time_s, dtype=np.float64),
        "metadata": {
            "capsule_id": cfg["capsule_id"],
            "robot": cfg["robot"],
            "root_rot_order": cfg["output"]["root_rot_order"],
            "primary_retarget": True,
            "timeline": {
                "authoritative": "time_s/source_frame_float",
                "target_fps": float(preparation.target_fps),
                "source_fps": float(cfg["source"]["sampling_rate_hz"]),
                "primary_target_npz": f"{run.name}_primary_target.npz",
            },
            "mapping_offset_method": "approved_robot_asset",
            "mapping_offset_asset": preparation.offset_path.relative_to(
                repo_root_from(config_path)
            ).as_posix(),
            "resolved_mapping_offsets_wxyz": resolved_offsets,
            "orientation_residual_summary_deg": residual_summary,
            "iteration_diagnostics_enabled": bool(iteration_diagnostics),
            "iteration_joint_delta_diagnostics_enabled": bool(iteration_diagnostics),
            "solver_convergence": {
                "max_iterations_per_frame": int(settings.max_iterations),
                "joint_delta_threshold_deg": float(settings.convergence_joint_delta_deg),
                "consecutive_iterations_required": int(
                    settings.convergence_consecutive_iterations
                ),
                "criterion": "max_abs_hinge_joint_delta_between_iterations",
            },
            "joint_velocity_limit": {
                "enabled": bool(settings.velocity_limit_enabled),
                "default_rad_s": float(settings.velocity_limit_default_rad_s),
                "reference": "previous_output_frame_final_q",
                "frame_dt_s": float(settings.output_frame_dt_s),
            },
            "interframe_joint_velocity_limit": {
                "enabled": bool(settings.velocity_limit_enabled),
                "default_rad_s": float(settings.velocity_limit_default_rad_s),
                "reference": "previous_output_frame_final_q",
                "frame_dt_s": float(settings.output_frame_dt_s),
            },
            "interframe_joint_acceleration_limit": {
                "enabled": bool(settings.acceleration_limit_enabled),
                "mode": "per_iteration_soft_boundary_task",
                "weight_at_2x_limit": float(settings.acceleration_weight_at_2x_limit),
                "limits_rad_s2": dict(settings.acceleration_limit_by_joint),
                "reference": "two_previous_output_frame_final_q",
                "frame_dt_s": float(settings.output_frame_dt_s),
            },
            "joint_limit_avoidance": {
                "enabled": bool(settings.joint_limit_avoidance.get("enabled", False)),
                "mode": "dynamic_dof_damping",
                "limit_zone_percent": float(preparation.joint_limit_zone_percent),
                "default_base_cost": float(preparation.joint_limit_base_cost),
                "default_max_cost": float(preparation.joint_limit_max_cost),
            },
            "temporal_regularization": {
                "enabled": bool(settings.temporal_regularization_enabled),
                "cost": float(settings.temporal_regularization_cost),
                "first_frame_regularized": False,
                "reference": "previous_retargeted_frame_final_q",
            },
        },
    }
    offset_settings = dict(cfg.get("foot_to_ground_offset", {}))
    diagnostics = build_primary_post_diagnostics(
        primary_motion=out,
        meva_csv=(repo_root_from(config_path) / cfg["source"]["file"]).resolve(),
        robot_xml=(repo_root_from(config_path) / cfg["robot"]["mjcf"]).resolve(),
        config=cfg,
        primary_target_npz=preparation.primary_target_path,
        calibration_settings=CalibrationSettings(
            geom_flatness_threshold_m=0.0,
            gcp_contact_threshold=0.0,
            # Corrected GCP is intentionally not persisted in this dataset.
            # Corrected GCP belongs to Main/view. These defaults are only used
            # by the shared analyzer and corrected values are not persisted.
            gcp_smoothing_ms=150.0,
            gcp_min_offset=0.2,
            gcp_max_offset=0.99,
            gcp_power_number=2.0,
        ),
        robot_foot_ground_height_m=float(offset_settings.get("robot_m", 0.035)),
    )
    final_target_path = run / f"{run.name}_primary_target.npz"
    shutil.move(str(preparation.primary_target_path), final_target_path)
    out["metadata"]["timeline"]["primary_target_npz"] = final_target_path.name
    out["metadata"]["primary_post_diagnostics"] = {
        "pelvis_foot_scale_g": diagnostics.metadata["pelvis_foot_scale_g"],
    }
    out["primary_post_root_pos"] = diagnostics.postprocessed_root_pos
    out["primary_post_pelvis_targets_z"] = diagnostics.pelvis_targets_z
    out["primary_post_pelvis_shifts_z"] = diagnostics.pelvis_shifts_z
    out["metadata"]["primary_postprocess"] = diagnostics.metadata[
        "primary_postprocess"
    ]
    # Primary's persisted motion is the post-processed motion.  root_rot and
    # dof_pos are unchanged; replacing root_pos applies the same frame-wise Z
    # translation to Pelvis, both Feet, and all contact GEOMs during FK.
    if diagnostics.metadata["primary_postprocess"]["completed"]:
        out["root_pos"] = diagnostics.postprocessed_root_pos.copy()
    joint_names = [name for _, name, _, _, _, _, _ in hinge_info(preparation.model)]
    motion_path = run / f"{run.name}_primary.npz"
    canonical = save_motion_npz(
        motion_path,
        out,
        joint_names=joint_names,
        root_rot_order=str(cfg["output"].get("root_rot_order", "xyzw")),
    )
    target = load_primary_target(final_target_path)
    viewer_path = write_primary_viewer(
        path=run / f"{run.name}_primary_viewer.bin",
        repo_root=repo_root_from(config_path),
        config=cfg,
        motion=canonical,
        target=target,
        result=result,
        mapping_offsets=preparation.mapping_offsets,
        offset_details=preparation.offset_details,
        post_diagnostics=diagnostics,
        analytic_joint_target_profile=preparation.analytic_joint_target_profile,
    )
    if debug_artifacts:
        _write_analytic_joint_target_diagnostics(run, preparation)
        primary_post_path, _ = write_primary_post_diagnostics(
            run / f"{run.name}_primary_post.csv", diagnostics
        )
        validation_metadata_path = write_stage_validation_artifacts(
            output_dir=run,
            file_id=run.name,
            stage="primary",
            repo_root=repo_root_from(config_path),
            config=cfg,
            motion=out,
        )
        print("Primary post debug data:", primary_post_path)
        print("Primary frame validation debug data:", validation_metadata_path)
    if debug_artifacts and cfg["output"].get("save_diagnostics_csv", True):
        with (run / "diagnostics.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "source_frame", "max_joint_limit_cost", "max_orientation_error_deg",
                "iterations_used", "converged", "final_max_joint_delta_deg",
            ])
            writer.writerows(result.diagnostics)
    converged_count = sum(1 for row in result.diagnostics if bool(row[4]))
    print(
        "Convergence:",
        f"{converged_count}/{len(result.diagnostics)} frames converged before/at the ceiling",
        f"(max_iterations={settings.max_iterations}, "
        f"delta_threshold={settings.convergence_joint_delta_deg:g} deg)",
    )
    print("Done:", run)
    print("Primary target:", final_target_path)
    print("Primary motion:", motion_path)
    print("Primary viewer:", viewer_path)
    print("dof_pos shape:", out["dof_pos"].shape)
    return run, out


def _write_primary_failure_outputs(
    *, config_path: Path, cfg: dict, preparation, failure: IKSequenceFailure,
    initial_q: np.ndarray, checkpoint_path: Path | None = None,
) -> Path:
    run_id = str(cfg["output"]["run_id"])
    run = next_run_dir(
        config_path.parent, run_id,
        overwrite_existing=bool(cfg["output"].get("overwrite_existing", False)),
    )
    total = len(preparation.frame_specs)
    completed = len(failure.result.qpos)
    partial_count = min(total, completed + 1)
    failed_spec = preparation.frame_specs[failure.output_index]
    failed_q = (
        np.asarray(failed_spec.initial_q, dtype=float)
        if failed_spec.initial_q is not None
        else np.asarray(initial_q, dtype=float)
    )
    qpos = (list(failure.result.qpos) + [failed_q])[:partial_count]
    frame_status = np.zeros(partial_count, dtype=np.uint8)
    frame_status[:completed] = np.asarray(
        [
            4 if index < len(failure.result.collision_backtracking_rows)
            and failure.result.collision_backtracking_rows[index].get(
                "collision_blocked", False
            ) else (0 if bool(row[4]) else 1)
            for index, row in enumerate(failure.result.diagnostics)
        ],
        dtype=np.uint8,
    )
    frame_status[-1] = 2
    diagnostics = list(failure.result.diagnostics)
    diagnostics.append((failure.source_frame, 0.0, 0.0, 0, False, 0.0))
    diagnostic_values = {
        key: (list(values) + [0.0])[:partial_count]
        for key, values in failure.result.diagnostic_values_by_key.items()
    }
    partial_result = replace(
        failure.result, qpos=np.asarray(qpos), diagnostics=diagnostics,
        diagnostic_values_by_key=diagnostic_values,
        collision_backtracking_rows=(
            list(failure.result.collision_backtracking_rows) + [{
                "output_frame": int(failure.output_index),
                "source_frame": int(failure.source_frame),
                "was_blocked": False,
                "collision_blocked": False,
                "blocked_iterations": 0,
                "final_step_scale": 1.0,
                "final_gain": 0.0,
                "blocking_pairs": [],
            }]
        )[:partial_count],
    )
    roots, rotations, joints = [], [], []
    root_order = str(cfg["output"].get("root_rot_order", "xyzw"))
    for q in partial_result.qpos:
        pos, rot, dof = extract_output(preparation.model, q, root_order)
        roots.append(pos);rotations.append(rot);joints.append(dof)
    motion = canonical_motion({
        "root_pos": np.asarray(roots),
        "root_rot": np.asarray(rotations),
        "dof_pos": np.asarray(joints),
        "fps": float(preparation.target_fps),
        "source_frame_indices": np.asarray(
            preparation.source_frame_indices[:partial_count], dtype=np.int32
        ),
        "source_frame_float": np.asarray(
            preparation.source_frame_float[:partial_count], dtype=np.float64
        ),
        "time_s": np.asarray(preparation.time_s[:partial_count], dtype=np.float64),
    }, joint_names=[name for _, name, _, _, _, _, _ in hinge_info(preparation.model)],
       root_rot_order=root_order)
    frame_errors = [{
        "frame_index": failure.output_index,
        "source_frame": failure.source_frame,
        "status": "solver error",
        "error": str(failure),
    }]
    snapshot = dict(cfg)
    snapshot["schema_version"] = str(snapshot.get("schema_version") or "1.0")
    snapshot["name"] = str(
        snapshot.get("name") or snapshot.get("config_name") or config_path.stem
    )
    snapshot["run_status"] = "partial"
    snapshot["primary_runtime_context"] = {
        "capsule_id": cfg.get("capsule_id"),
        "fps": float(preparation.target_fps),
        "frame_count": total,
        "completed_frame_count": completed,
        "failed_output_frame": failure.output_index,
        "failed_source_frame": failure.source_frame,
        "frame_range": cfg.get("frame_range", {}),
    }
    snapshot["frame_errors"] = frame_errors
    (run / f"{run_id}_primary_config.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    target = load_primary_target(preparation.primary_target_path)
    primary_target_timeline_fields = {
        "frame", "time_s", "source_frame_float", "source_frame_nearest",
        "segment_quat", "pelvis_xyz_m", "left_foot_xyz_m", "right_foot_xyz_m",
        "pelvis_z_m", "left_foot_z_m", "right_foot_z_m",
        "gcp_left_ff", "gcp_left_ca", "gcp_right_ff", "gcp_right_ca",
    }
    partial_target = {
        key: (
            value[:partial_count]
            if key in primary_target_timeline_fields
            and isinstance(value, np.ndarray)
            else value
        )
        for key, value in target.items()
    }
    write_primary_viewer(
        path=run / f"{run_id}_primary_viewer.bin",
        repo_root=repo_root_from(config_path), config=snapshot,
        motion=motion, target=partial_target, result=partial_result,
        mapping_offsets=preparation.mapping_offsets,
        offset_details=preparation.offset_details, post_diagnostics=None,
        analytic_joint_target_profile=replace(
            preparation.analytic_joint_target_profile,
            target_rad=preparation.analytic_joint_target_profile.target_rad[:partial_count],
            target_enabled=preparation.analytic_joint_target_profile.target_enabled[:partial_count],
            selected_branch=preparation.analytic_joint_target_profile.selected_branch[:partial_count],
            singularity_flag=preparation.analytic_joint_target_profile.singularity_flag[:partial_count],
        ),
        frame_status=frame_status, frame_errors=frame_errors,
    )
    (run / f"{run_id}_error.log").write_text(
        "\n".join((
            f"timestamp_utc: {datetime.now(timezone.utc).isoformat()}",
            f"capsule_id: {cfg.get('capsule_id', '')}",
            f"primary_id: {run_id}",
            f"completed_frames: {completed} / {total}",
            f"failed_output_frame: {failure.output_index}",
            f"failed_source_frame: {failure.source_frame}",
            f"error: {type(failure).__name__}: {failure}",
            "", "traceback:", "".join(traceback.format_exception(failure)),
        )) + "\n",
        encoding="utf-8",
    )
    if checkpoint_path is not None and checkpoint_path.is_file():
        shutil.copy2(checkpoint_path, run / checkpoint_path.name)
    preparation.primary_target_path.unlink(missing_ok=True)
    print(f"Primary partial viewer: {run / f'{run_id}_primary_viewer.bin'}", flush=True)
    print(f"Primary error log: {run / f'{run_id}_error.log'}", flush=True)
    return run


def main(config_path: Path, iteration_diagnostics: bool = False):
    config_path = config_path.resolve()
    cfg = load_json(config_path)
    run_id = str(cfg.get("output", {}).get("run_id", "auto"))
    if run_id == "auto":
        raise ValueError("Primary target generation requires an allocated run ID")
    primary_target_path = config_path.parent / f".{run_id}_primary_target.npz"
    build_primary_target(
        cfg=cfg,
        repo_root=repo_root_from(config_path),
        output_path=primary_target_path,
    )
    preparation = prepare_primary(
        config_path=config_path,
        cfg=cfg,
        repo_root=repo_root_from(config_path),
        primary_target_path=primary_target_path,
        iteration_diagnostics=iteration_diagnostics,
    )
    checkpoint_path = config_path.parent / f"{run_id}_primary_checkpoint.npz"
    target_sha256 = _target_content_sha256(primary_target_path)
    checkpoint_enabled = not (
        iteration_diagnostics
        or bool(cfg.get("output", {}).get("save_debug_artifacts", False))
    )
    resume_result = (
        None
        if not checkpoint_enabled
        else _load_primary_checkpoint(
            checkpoint_path,
            cfg=cfg,
            target_sha256=target_sha256,
            diagnostic_keys=preparation.diagnostic_keys,
            frame_count=len(preparation.frame_specs),
        )
    )
    initial_q = preparation.initial_configuration.q.copy()
    try:
        result = solve_ik_sequence(
            model=preparation.model,
            initial_configuration=preparation.initial_configuration,
            frame_specs=preparation.frame_specs,
            solver_settings=preparation.solver_settings,
            diagnostic_keys=preparation.diagnostic_keys,
            resume_result=resume_result,
            checkpoint_callback=(
                None
                if not checkpoint_enabled
                else lambda completed, partial: _write_primary_checkpoint(
                    checkpoint_path,
                    cfg=cfg,
                    target_sha256=target_sha256,
                    completed=completed,
                    result=partial,
                )
            ),
        )
    except IKSequenceFailure as failure:
        _write_primary_failure_outputs(
            config_path=config_path, cfg=cfg, preparation=preparation,
            failure=failure, initial_q=initial_q,
            checkpoint_path=checkpoint_path,
        )
        raise RuntimeError(str(failure)) from failure
    output = _write_primary_outputs(
        config_path=config_path,
        cfg=cfg,
        preparation=preparation,
        result=result,
        iteration_diagnostics=iteration_diagnostics,
    )
    checkpoint_path.unlink(missing_ok=True)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument(
        "--iteration-diagnostics",
        action="store_true",
        help=(
            "Write per-iteration orientation residuals and hinge-joint "
            "delta diagnostics."
        ),
    )
    args = parser.parse_args()
    main(args.config, iteration_diagnostics=args.iteration_diagnostics)
