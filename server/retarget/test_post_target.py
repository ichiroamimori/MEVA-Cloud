from __future__ import annotations

import unittest
import hashlib
import json
import tempfile
from pathlib import Path

import numpy as np
import mujoco

from server.retarget.post_target import (
    build_post_target,
)
from server.retarget.post_relative_contact import (
    _contact_corrections, _parse_spec, _entity, _entity_world,
)
from server.retarget.main_target import load_main_target
from server.retarget.main_prepare import prepare_main_ik_from_target
from server.retarget.post_retarget import _merge_position_weights, _post_position_weight_rows
from server.retarget.position_targets import BodyPointPositionTask
from server.robot_registry import resolve_variant
from server.retarget.robot_runtime_definition import load_robot_runtime_definition_for_config
from server.retarget.foot_support import load_foot_support_definition, support_point_world_positions
from server.retarget.ik_solver import extract_output
from server.retarget.motion_io import save_motion_npz


class PostTargetTests(unittest.TestCase):
    def test_legacy_post_generation_for_g1_and_k1(self):
        root = Path(__file__).resolve().parents[2]
        for variant in ("g1_29dof", "k1_22dof"):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as directory:
                cfg = json.loads((root / (
                    "server/retarget_assets/configs/meva/unitree/g1_29dof/main_standard.json"
                )).read_text(encoding="utf-8"))
                cfg["robot"] = resolve_variant(variant, root=root).runtime_robot(root)
                cfg["mappings"] = []
                # This shared fixture starts from G1 Config; its numeric collision
                # geom IDs do not describe K1. Test target/IK integration without them.
                cfg["self_collision_avoidance"]["selected_pairs"] = []
                for section in ("joint_limit_avoidance", "interframe_joint_velocity_limit",
                                "interframe_joint_acceleration_limit"):
                    cfg[section]["overrides"] = {}
                runtime = load_robot_runtime_definition_for_config(root, cfg)
                model = runtime.model
                pelvis = runtime.pelvis_reference
                cfg["mappings"] = [{"target_link": pelvis.body_name,
                                    "orientation_mode": "full", "orientation_weight": 1.0}]
                support = load_foot_support_definition(model, cfg)
                data = mujoco.MjData(model)
                data.qpos[:] = runtime.initial_qpos
                mujoco.mj_forward(model, data)
                pelvis_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, pelvis.body_name)
                n = 5
                repeat = lambda value: np.repeat(np.asarray(value)[None], n, axis=0)
                arrays = {
                    "schema_version": np.asarray("1.2"), "target_fps": np.asarray(30.0),
                    "frame": np.arange(n), "time_s": np.arange(n) / 30,
                    "source_frame_float": np.arange(n) * (100 / 30),
                    "source_frame_nearest": np.rint(np.arange(n) * (100 / 30)).astype(int),
                    "quaternion_order": np.asarray("wxyz"),
                    "pelvis_target_xyz": repeat(data.xpos[pelvis_id]),
                    "pelvis_reference_target_xyz": repeat(pelvis.world_position(model, data)),
                    "pelvis_reference_body": np.asarray(pelvis.body_name),
                    "pelvis_reference_local_position": np.asarray(pelvis.local_position),
                    "pelvis_target_quat": repeat(data.xquat[pelvis_id]),
                    "link_names": np.asarray([pelvis.body_name]),
                    "link_orientation_mode": np.asarray(["full"]),
                    "link_axis_local": np.zeros((1, 3)),
                    "link_target_quat": repeat(data.xquat[[pelvis_id]]),
                }
                for side, item in support.sides.items():
                    xyz = support_point_world_positions(data, item)
                    direction = data.xpos[item.body_id] - pelvis.world_position(model, data)
                    arrays.update({
                        f"{side}_pelvis_to_foot_direction": repeat(direction / np.linalg.norm(direction)),
                        f"{side}_gcp_corrected": np.ones(n),
                        f"gcp_{side}_ca": np.ones(n),
                        f"gcp_{side}_ff": np.ones(n),
                        f"{side}_min_geom_index": np.full(n, np.argmin(xyz[:, 2])),
                        f"{side}_geom_target_z": repeat(xyz[:, 2]),
                        f"{side}_geom_names": np.asarray(item.display_names),
                        f"{side}_support_body": np.asarray(item.body_name),
                        f"{side}_support_local_position": np.asarray(item.local_positions),
                    })
                directory = Path(directory)
                source = directory / "main_target.npz"
                motion_path = directory / "main.npz"
                output = directory / "post_target.npz"
                np.savez_compressed(source, **arrays)
                pos, rot, dof = extract_output(model, data.qpos, "xyzw")
                motion = {"fps": 30.0, "root_pos": repeat(pos), "root_rot": repeat(rot),
                          "dof_pos": repeat(dof), "source_frame_float": arrays["source_frame_float"],
                          "source_frame_nearest": arrays["source_frame_nearest"]}
                save_motion_npz(motion_path, motion, joint_names=list(runtime.output_joint_names),
                                root_rot_order="xyzw")
                spec = {"schema_version": "2.0", "generator": "relative_contact",
                        "release_distance_m": 0.30, "event_window_frames": 10, "frame_space": "output",
                        "start_frame": 0, "end_frame": 4, "events": [{"frame": 1}, {"frame": 2}],
                        "first": {"type": "link", "name": support.sides["left"].body_name,
                                  "local_xyz_m": [0.02, 0.01, 0.03]},
                        "second": {"type": "link", "name": support.sides["right"].body_name,
                                   "local_xyz_m": [0.01, 0.02, 0.03]}}
                summary = build_post_target(repo_root=root, output_path=output,
                    main_motion_path=motion_path, main_target_path=source, cfg=cfg, spec=spec)
                _merge_position_weights(cfg, _post_position_weight_rows(cfg, summary))
                preparation = prepare_main_ik_from_target(main_target_npz=output, cfg=cfg)
                target = load_main_target(output)
                self.assertEqual(target["position_target_xyz"].shape, (n, 10, 3))
                np.testing.assert_allclose(target["initial_qpos"], repeat(runtime.initial_qpos))
                for offset in (0, 4):
                    np.testing.assert_allclose(
                        target["position_target_xyz"][:, offset:offset + 4, 2].min(axis=1),
                        0.0, atol=1e-12,
                    )
                np.testing.assert_allclose(target["position_target_xyz"][0], target["position_target_xyz"][-1])
                prepared = preparation.solver_frame_specs[1].prepare(preparation.initial_configuration)
                self.assertEqual(sum(isinstance(task, BodyPointPositionTask) for task in prepared.tasks), 10)
                # A current target follows the strict path and remains usable as input.
                build_post_target(repo_root=root, output_path=directory / "current_post.npz",
                    main_motion_path=motion_path, main_target_path=output, cfg=cfg, spec=spec)
                from server.retarget.post_retarget import run_post
                config_path = directory / "post_config.json"
                spec_path = directory / "post.json"
                cfg["post_id"] = "short_post"
                config_path.write_text(json.dumps(cfg), encoding="utf-8")
                spec_path.write_text(json.dumps(spec), encoding="utf-8")
                post_motion, post_target = run_post(config_path=config_path,
                    main_motion_path=motion_path, main_target_path=source, spec_path=spec_path)
                from server.retarget.motion_io import load_motion
                result_motion = load_motion(post_motion)
                self.assertEqual(len(result_motion["root_pos"]), n)
                self.assertTrue(np.isfinite(result_motion["dof_pos"]).all())
                np.testing.assert_allclose(result_motion["source_frame_float"], motion["source_frame_float"])
                self.assertTrue(post_motion.with_suffix(".pkl").is_file())
                self.assertTrue(post_target.is_file())
                saved = json.loads(config_path.read_text(encoding="utf-8"))["post"]
                self.assertEqual(saved["spec_schema_version"], "2.0")
                self.assertIn("diagnostics", saved["summary"])
                self.assertFalse((directory / "short_post_targets.csv").exists())
                import csv
                debug_path = directory / "debug_targets.csv"
                debug_spec = dict(spec, debug_csv=True)
                build_post_target(repo_root=root, output_path=directory / "debug_target.npz",
                    main_motion_path=motion_path, main_target_path=source, cfg=cfg,
                    spec=debug_spec, debug_csv_path=debug_path)
                with debug_path.open(encoding="utf-8-sig", newline="") as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), 2 * n)
                self.assertEqual(float(rows[0]["final_weight"]), 0)
                self.assertEqual(float(rows[2]["final_weight"]), 1)
                self.assertEqual(int(rows[2]["nearest_event_frame"]), 1)
                for axis in ("x", "y", "z"):
                    self.assertIn(f"full_correction_{axis}", rows[0])
                arrays["source_frame_float"] = arrays["source_frame_float"] + 1
                np.savez_compressed(source, **arrays)
                with self.assertRaisesRegex(ValueError, "source timelines differ"):
                    build_post_target(repo_root=root, output_path=output,
                        main_motion_path=motion_path, main_target_path=source, cfg=cfg, spec=spec)
                arrays["source_frame_float"] = arrays["source_frame_float"] - 1
                arrays["left_support_local_position"] = arrays["left_support_local_position"] + 0.01
                np.savez_compressed(source, **arrays)
                with self.assertRaisesRegex(ValueError, "Foot support does not match"):
                    build_post_target(repo_root=root, output_path=output,
                        main_motion_path=motion_path, main_target_path=source, cfg=cfg, spec=spec)

    def test_geom_point_uses_its_own_rotated_local_frame(self):
        model = mujoco.MjModel.from_xml_string('''<mujoco><worldbody>
          <body name="a" pos="1 2 3" euler="0 0 30">
            <geom name="g" type="box" size=".1 .1 .1" pos=".2 .3 .4" euler="0 0 90"/>
          </body><body name="b" pos="-1 -2 -3" euler="0 45 0"/>
        </worldbody></mujoco>''')
        data = mujoco.MjData(model)
        mujoco.mj_forward(model, data)
        local = np.asarray([0.1, 0.02, 0.03])
        first = _entity(model, {"type": "geom", "name": "g", "local_xyz_m": local}, "first")
        second = _entity(model, {"type": "link", "name": "b", "local_xyz_m": local}, "second")
        np.testing.assert_allclose(_entity_world(data, first),
            data.geom_xpos[first.geom_id] + data.geom_xmat[first.geom_id].reshape(3, 3) @ local)
        np.testing.assert_allclose(_entity_world(data, second),
            data.xpos[second.body_id] + data.xmat[second.body_id].reshape(3, 3) @ local)

    def test_existing_v12_main_generates_v2_post_and_prepares_ten_points(self):
        root = Path(__file__).resolve().parents[2]
        main_dir = root / (
            "workspace/users/local_user/capsules/2609090003/retarget/"
            "g1_29dof/2609090002/2609090002-01"
        )
        target_path = main_dir / "2609090002-01_main_target.npz"
        if not target_path.exists():
            self.skipTest("Representative legacy Main result is not installed")
        motion_path = main_dir / "2609090002-01_main.npz"
        config_path = main_dir / "2609090002-01_main_config.json"
        spec_path = main_dir / "post.json"
        inputs = [target_path, motion_path, config_path, spec_path]
        before = [hashlib.sha256(path.read_bytes()).digest() for path in inputs]
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        spec.update(schema_version="2.0", generator="relative_contact",
                    release_distance_m=0.30, event_window_frames=10)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "post_target.npz"
            summary = build_post_target(
                repo_root=root, output_path=output, main_motion_path=motion_path,
                main_target_path=target_path, cfg=cfg, spec=spec,
            )
            target = load_main_target(output, expected_frames=4656, expected_fps=30.0)
            self.assertEqual(str(target["schema_version"]), "2.0")
            self.assertEqual(target["position_target_xyz"].shape, (4656, 10, 3))
            for event in summary["events"]:
                frame = event["output_frame"]
                self.assertEqual(frame, event["requested_frame"])
                np.testing.assert_allclose(
                    target["position_target_xyz"][frame, -2:],
                    np.tile(event["contact_world_xyz_m"], (2, 1)), atol=1e-12,
                )
            _merge_position_weights(cfg, _post_position_weight_rows(cfg, summary))
            preparation = prepare_main_ik_from_target(main_target_npz=output, cfg=cfg)
            self.assertEqual(target["initial_qpos"].shape, (4656, preparation.model.nq))
            prepared = preparation.solver_frame_specs[0].prepare(preparation.initial_configuration)
            tasks = [task for task in prepared.tasks if isinstance(task, BodyPointPositionTask)]
            self.assertEqual(len(tasks), 10)
            for task in tasks[:8]:
                np.testing.assert_allclose(task.cost, [0, 0, 1])
            for task in tasks[-2:]:
                np.testing.assert_allclose(task.compute_error(preparation.initial_configuration), 0, atol=1e-12)
            cfg["main"]["gcp_power_number"] = 1.0 if cfg["main"].get("gcp_power_number") != 1.0 else 2.0
            changed_path = Path(directory) / "changed_ground_target.npz"
            build_post_target(repo_root=root, output_path=changed_path,
                main_motion_path=motion_path, main_target_path=target_path, cfg=cfg, spec=spec)
            changed = load_main_target(changed_path)
            np.testing.assert_array_equal(changed["initial_qpos"], target["initial_qpos"])
            np.testing.assert_array_equal(changed["position_target_xyz"][:, 8:], target["position_target_xyz"][:, 8:])
            np.testing.assert_array_equal(changed["position_target_xyz"][:, :8, :2], target["position_target_xyz"][:, :8, :2])
            self.assertGreater(float(np.max(np.abs(
                changed["position_target_xyz"][:, :8, 2] - target["position_target_xyz"][:, :8, 2]
            ))), 1e-6)
        self.assertEqual(before, [hashlib.sha256(path.read_bytes()).digest() for path in inputs])

    def test_first_ratio_contact_position(self):
        first = np.asarray([1.0, 2.0, 3.0])
        second = np.asarray([5.0, 6.0, 7.0])

        contact, first_corr, second_corr = _contact_corrections(first, second, 0.0)
        np.testing.assert_allclose(contact, second)
        np.testing.assert_allclose(first_corr, second - first)
        np.testing.assert_allclose(second_corr, 0.0)

        contact, first_corr, second_corr = _contact_corrections(first, second, 0.5)
        np.testing.assert_allclose(contact, [3.0, 4.0, 5.0])
        np.testing.assert_allclose(first_corr, [2.0, 2.0, 2.0])
        np.testing.assert_allclose(second_corr, [-2.0, -2.0, -2.0])

        contact, first_corr, second_corr = _contact_corrections(first, second, 1.0)
        np.testing.assert_allclose(contact, first)
        np.testing.assert_allclose(first_corr, 0.0)
        np.testing.assert_allclose(second_corr, first - second)

    def test_default_post_position_weight_is_100_on_all_axes(self):
        summary = {
            "first": {"body": "left_hand", "point": "first_contact"},
            "second": {"body": "right_hand", "point": "second_contact"},
        }
        cfg = {}
        rows = _post_position_weight_rows(cfg, summary)
        self.assertEqual(cfg["post"]["position_weight_xyz"], [100.0, 100.0, 100.0])
        self.assertEqual(
            [(row["x"], row["y"], row["z"]) for row in rows],
            [(100.0, 100.0, 100.0), (100.0, 100.0, 100.0)],
        )

    def test_source_frames_resolve_to_sampled_output(self):
        source = np.asarray([0.0, 3.333333, 6.666667, 10.0, 13.333333, 16.666667])
        spec = {
            "schema_version": "2.0",
            "release_distance_m": 0.30, "event_window_frames": 10,
            "generator": "relative_contact",
            "frame_space": "source",
            "start_frame": 0,
            "end_frame": 16,
            "first_ratio": 0.25,
            "events": [{"frame": 10}],
        }
        parsed = _parse_spec(
            spec, source_frames=source, frame_count=len(source)
        )
        start, end, events = parsed.start, parsed.end, parsed.events
        self.assertEqual((start, end), (0, 5))
        self.assertEqual(events[0].output_frame, 3)
        self.assertEqual(events[0].first_ratio, 0.25)
        self.assertEqual(parsed.frame_space, "source")
        self.assertFalse(parsed.debug_csv)

    def test_event_ratio_can_override_default(self):
        source = np.arange(10, dtype=np.float64)
        spec = {
            "schema_version": "2.0",
            "release_distance_m": 0.30, "event_window_frames": 10,
            "generator": "relative_contact",
            "frame_space": "output",
            "start_frame": 0,
            "end_frame": 9,
            "first_ratio": 0.5,
            "events": [{"frame": 3}, {"frame": 6, "first_ratio": 0.8}],
        }
        parsed = _parse_spec(
            spec, source_frames=source, frame_count=len(source)
        )
        events = parsed.events
        self.assertEqual(events[0].first_ratio, 0.5)
        self.assertEqual(events[1].first_ratio, 0.8)


if __name__ == "__main__":
    unittest.main()
