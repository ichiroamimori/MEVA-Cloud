from __future__ import annotations

import tempfile
import unittest
import json
from copy import deepcopy
import pickle
from pathlib import Path

import numpy as np
import mujoco

from server.retarget.main_calibration import _free_joint_qpos_addr, _hinge_joints, _qpos_from_primary_frame
from server.retarget.foot_support import load_foot_support_definition, support_point_world_positions
from server.retarget.main_prepare import prepare_main_ik_from_target
from server.retarget.position_targets import (
    BodyPointPositionTask,
    PositionTargetDefinition,
    position_target_arrays,
)
from server.retarget.main_target import _target_z, build_main_target, load_main_target
from server.retarget.robot_runtime_definition import (
    load_robot_runtime_definition_for_config,
)


class MainTargetTest(unittest.TestCase):
    def test_common_delta_preserves_foot_shape(self):
        base = np.asarray([[0.03, 0.05, 0.04, 0.06], [-0.01, 0.01, 0.00, 0.02]])
        target = _target_z(base, np.asarray([0.6, 0.2]))
        np.testing.assert_allclose(target[0] - base[0], -0.018)
        np.testing.assert_allclose(target[1] - base[1], 0.01)
        np.testing.assert_allclose(np.diff(target, axis=1), np.diff(base, axis=1))

    def test_schema_loader(self):
        n = 3
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample_main_target.npz"
            np.savez_compressed(
                path,
                schema_version=np.asarray("2.0"), target_fps=np.asarray(30.0),
                frame=np.arange(n), time_s=np.arange(n) / 30.0,
                source_frame_float=np.arange(n, dtype=np.float64),
                source_frame_nearest=np.arange(n, dtype=np.int64),
                initial_qpos=np.zeros((n, 7)),
                pelvis_target_xyz=np.zeros((n, 3)),
                pelvis_target_quat=np.tile([1.0, 0.0, 0.0, 0.0], (n, 1)),
                quaternion_order=np.asarray("wxyz"),
                link_names=np.asarray(["pelvis"]),
                link_orientation_mode=np.asarray(["full"]),
                link_axis_local=np.zeros((1, 3)),
                link_target_quat=np.tile([[[1.0, 0.0, 0.0, 0.0]]], (n, 1, 1)),
                left_pelvis_to_foot_direction=np.tile([0.0, 0.0, -1.0], (n, 1)),
                right_pelvis_to_foot_direction=np.tile([0.0, 0.0, -1.0], (n, 1)),
                left_gcp_corrected=np.asarray([0.0, 0.5, 1.0]),
                right_gcp_corrected=np.asarray([1.0, 0.5, 0.0]),
                left_min_geom_index=np.asarray([0, 1, 2]),
                right_min_geom_index=np.asarray([3, 2, 1]),
                left_geom_target_z=np.zeros((n, 4)),
                right_geom_target_z=np.zeros((n, 4)),
                left_geom_names=np.asarray(["l0", "l1", "l2", "l3"]),
                right_geom_names=np.asarray(["r0", "r1", "r2", "r3"]),
                position_target_body=np.asarray([
                    "left_foot", "left_foot", "left_foot", "left_foot",
                    "right_foot", "right_foot", "right_foot", "right_foot",
                ]),
                position_target_point=np.asarray([
                    "l0", "l1", "l2", "l3", "r0", "r1", "r2", "r3",
                ]),
                position_target_local_position=np.zeros((8, 3)),
                position_target_xyz=np.zeros((n, 8, 3)),
            )
            loaded = load_main_target(path, expected_frames=n, expected_fps=30.0)
            self.assertTrue({
                "schema_version", "target_fps", "frame", "time_s",
                "source_frame_float", "source_frame_nearest", "initial_qpos",
                "pelvis_target_xyz", "pelvis_target_quat", "quaternion_order",
                "link_names", "link_orientation_mode", "link_axis_local",
                "link_target_quat", "left_pelvis_to_foot_direction",
                "right_pelvis_to_foot_direction",
                "left_gcp_corrected", "right_gcp_corrected",
                "left_min_geom_index", "right_min_geom_index",
                "left_geom_target_z", "right_geom_target_z",
                "left_geom_names", "right_geom_names",
                "position_target_body", "position_target_point",
                "position_target_local_position", "position_target_xyz",
            }.issubset(set(loaded)))
            legacy = {key: value for key, value in loaded.items()
                      if key != "initial_qpos" and not key.startswith("position_target_")}
            legacy["schema_version"] = np.asarray("1.2")
            np.savez_compressed(path, **legacy)
            with self.assertRaisesRegex(ValueError, "initial_qpos"):
                load_main_target(path)
            load_main_target(path, allow_legacy_for_post=True)
            legacy["schema_version"] = np.asarray("2.0")
            np.savez_compressed(path, **legacy)
            with self.assertRaisesRegex(ValueError, "initial_qpos"):
                load_main_target(path, allow_legacy_for_post=True)
            legacy["schema_version"] = np.asarray("1.2")
            legacy["left_gcp_corrected"] = np.full(n, 2.0)
            np.savez_compressed(path, **legacy)
            with self.assertRaisesRegex(ValueError, "corrected GCP"):
                load_main_target(path, allow_legacy_for_post=True)

    def test_existing_ui_xyz_weights_drive_generic_foot_tasks(self):
        root = Path(__file__).resolve().parents[2]
        config_path = root / (
            "server/retarget_assets/configs/meva/unitree/g1_29dof/main_standard.json"
        )
        cfg = deepcopy(json.loads(config_path.read_text(encoding="utf-8")))
        runtime = load_robot_runtime_definition_for_config(root, cfg)
        model = runtime.model
        data = mujoco.MjData(model)
        data.qpos[:] = model.qpos0
        mujoco.mj_forward(model, data)
        support = load_foot_support_definition(model, cfg)
        self.assertIsNotNone(support)

        definitions = []
        support_xyz = []
        for side in ("left", "right"):
            side_def = support.sides[side]
            definitions.extend(
                PositionTargetDefinition(
                    body_name=side_def.body_name,
                    point_name=side_def.names[index],
                    local_position=side_def.local_positions[index],
                )
                for index in range(4)
            )
            support_xyz.append(support_point_world_positions(data, side_def))
        xyz = np.concatenate(support_xyz, axis=0)[None, :, :]
        position_arrays = position_target_arrays(definitions, xyz)

        pelvis = runtime.pelvis_reference
        pelvis_body_id = mujoco.mj_name2id(
            model, mujoco.mjtObj.mjOBJ_BODY, pelvis.body_name
        )
        pelvis_xyz = data.xpos[pelvis_body_id].copy()
        pelvis_ref_xyz = pelvis.world_position(model, data)
        link_names = [str(item["target_link"]) for item in cfg["mappings"]]
        link_ids = [
            mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name)
            for name in link_names
        ]
        link_modes = np.asarray([
            str(item.get("orientation_mode", "full")) for item in cfg["mappings"]
        ])
        link_axes = np.zeros((len(link_names), 3), dtype=float)
        # This test only needs cost routing, not meaningful axis targets.  The
        # G1 Main Standard may contain axis mappings, so provide unit vectors.
        for index, mode in enumerate(link_modes):
            if mode == "axis":
                link_axes[index] = [1.0, 0.0, 0.0]
        directions = {}
        for side in ("left", "right"):
            foot = data.xpos[support.sides[side].body_id] - pelvis_ref_xyz
            directions[side] = foot / np.linalg.norm(foot)

        weights = cfg["main"]["ground_contact_height_correction"][
            "sole_position_weights"
        ]
        weights["left"][0] = {"x": 2.0, "y": 3.0, "z": 4.0}

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "main_target.npz"
            np.savez_compressed(
                path,
                schema_version=np.asarray("2.0"),
                target_fps=np.asarray(30.0),
                frame=np.asarray([0]),
                time_s=np.asarray([0.0]),
                source_frame_float=np.asarray([0.0]),
                source_frame_nearest=np.asarray([0]),
                initial_qpos=np.asarray(model.qpos0, dtype=float)[None, :],
                pelvis_target_xyz=pelvis_xyz[None, :],
                pelvis_reference_target_xyz=pelvis_ref_xyz[None, :],
                pelvis_reference_body=np.asarray(pelvis.body_name),
                pelvis_reference_local_position=np.asarray(pelvis.local_position),
                pelvis_target_quat=np.asarray(data.xquat[pelvis_body_id])[None, :],
                quaternion_order=np.asarray("wxyz"),
                link_names=np.asarray(link_names),
                link_orientation_mode=link_modes,
                link_axis_local=link_axes,
                link_target_quat=np.asarray(data.xquat[link_ids])[None, :, :],
                left_pelvis_to_foot_direction=directions["left"][None, :],
                right_pelvis_to_foot_direction=directions["right"][None, :],
                left_gcp_corrected=np.asarray([1.0]),
                right_gcp_corrected=np.asarray([1.0]),
                left_min_geom_index=np.asarray([0]),
                right_min_geom_index=np.asarray([0]),
                left_geom_target_z=xyz[:, :4, 2],
                right_geom_target_z=xyz[:, 4:, 2],
                left_geom_names=np.asarray(support.sides["left"].display_names),
                right_geom_names=np.asarray(support.sides["right"].display_names),
                **position_arrays,
            )
            prepared = prepare_main_ik_from_target(main_target_npz=path, cfg=cfg)
            frame = prepared.solver_frame_specs[0].prepare(
                prepared.initial_configuration
            )
            tasks = [
                task for task in frame.tasks
                if isinstance(task, BodyPointPositionTask)
            ]
            self.assertEqual(len(tasks), 8)
            np.testing.assert_allclose(tasks[0].cost, [2.0, 3.0, 4.0])
            np.testing.assert_allclose(tasks[1].cost, [0.0, 0.0, 1.0])

    def test_representative_primary_build(self):
        root = Path(__file__).resolve().parents[2]
        primary_dir = root / (
            "workspace/users/local_user/capsules/2606050001/retarget/"
            "g1_29dof/2608230006"
        )
        config_path = primary_dir / "2608230006-01/2608230006-01_main_config.json"
        if not config_path.exists():
            self.skipTest("Representative Capsule is not available")
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        runtime = load_robot_runtime_definition_for_config(root, cfg)
        with (primary_dir / "2608230006_primary.pkl").open("rb") as stream:
            primary = pickle.load(stream)
        model = mujoco.MjModel.from_xml_path(str(root / cfg["robot"]["mjcf"]))
        support = load_foot_support_definition(model, cfg)
        data = mujoco.MjData(model)
        free_qadr = _free_joint_qpos_addr(model)
        hinges = _hinge_joints(model)
        contact = {}
        positions = {"left": [], "right": []}
        for frame_index in range(len(primary["root_pos"])):
            data.qpos[:] = _qpos_from_primary_frame(
                model, primary, frame_index, free_qadr, hinges
            )
            mujoco.mj_forward(model, data)
            for side in ("left", "right"):
                positions[side].append(
                    support_point_world_positions(data, support.sides[side])
                )
        for side in ("left", "right"):
            definition = support.sides[side]
            contact[side] = {
                "labels": list(definition.names),
                "display_names": definition.display_names,
                "body_name": definition.body_name,
                "body_id": definition.body_id,
                "local_positions": definition.local_positions,
                "xyz": np.asarray(positions[side]),
            }
        main_cfg = cfg["main"]
        offsets = cfg["foot_to_ground_offset"]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "representative_main_target.npz"
            build_main_target(
                output_path=output,
                primary=primary,
                primary_target_path=primary_dir / "2608230006_primary_target.npz",
                model=model,
                cfg=cfg,
                pelvis_reference=runtime.pelvis_reference,
                contact_geometry=contact,
                mapping_offset_path=config_path.parent / cfg["offsets"]["file"],
                fallback_common_scale=1.0,
                meva_foot_to_ground_offset_m=float(offsets["meva_m"]),
                robot_foot_to_ground_offset_m=float(offsets["robot_m"]),
                gcp_smoothing_ms=float(main_cfg["gcp_smoothing_ms"]),
                gcp_min_offset=float(main_cfg["gcp_min_offset"]),
                gcp_max_offset=float(main_cfg["gcp_max_offset"]),
                gcp_power_number=float(main_cfg["gcp_power_number"]),
            )
            target = load_main_target(
                output,
                expected_frames=len(primary["root_pos"]),
                expected_fps=float(primary["fps"]),
            )
            self.assertEqual(target["left_geom_target_z"].shape[1], 4)
            self.assertTrue(np.all(np.isfinite(target["right_geom_target_z"])))
            ik = prepare_main_ik_from_target(
                main_target_npz=output,
                cfg=cfg,
            )
            expected_q = _qpos_from_primary_frame(
                ik.model, primary, 0, _free_joint_qpos_addr(ik.model),
                _hinge_joints(ik.model),
            )
            np.testing.assert_allclose(ik.solver_frame_specs[0].initial_q, expected_q)
            prepared = ik.solver_frame_specs[0].prepare(ik.initial_configuration)
            position_tasks = [
                task for task in prepared.tasks
                if isinstance(task, BodyPointPositionTask)
            ]
            self.assertEqual(len(position_tasks), 8)
            self.assertTrue(all(task.k == 3 for task in position_tasks))
            self.assertTrue(all(np.allclose(task.cost[:2], 0.0) for task in position_tasks))
            self.assertTrue(all(float(task.cost[2]) > 0.0 for task in position_tasks))
            expected_spatial = 2 if cfg["spatial_constraints"][
                "pelvis_foot_direction"
            ]["enabled"] else 0
            self.assertEqual(
                len(prepared.tasks), len(cfg["mappings"]) + 8 + expected_spatial
            )
            self.assertEqual(
                [str(value) for value in target["link_names"]],
                [str(mapping["target_link"]) for mapping in cfg["mappings"]],
            )


if __name__ == "__main__":
    unittest.main()
