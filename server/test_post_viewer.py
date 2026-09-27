from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mujoco
import numpy as np
from fastapi import HTTPException

from server.api.retarget_artifact_api import resolve_post_result_dir
from server.api.retarget_run_api import (
    _allocate_post_id, _list_post_ids, _post_default_config_path,
    _post_result_dir, _release_post_reservation,
)
from server.api.retarget_robot_api import get_browser_robot_viewer_config, launch_registered_robot_viewer
from server.api.retarget_viewer_api import get_retarget_viewer_file, prepare_viewer
from server.retarget.ik_solver import extract_output
from server.retarget.motion_io import save_motion_npz
from server.retarget.viewer_data import MAGIC, build_retarget_viewer_bytes
from server.robot_registry import resolve_variant


ROOT = Path(__file__).resolve().parents[1]
CAPSULE = "2609090003"
RUN = "2609090002"
MAIN = RUN + "-01"
POST = MAIN + "-P01"


class PostViewerTests(unittest.TestCase):
    def test_post_ids_are_direct_children_and_legacy_container_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            main = Path(directory) / MAIN
            (main / "post" / POST).mkdir(parents=True)
            self.assertEqual(_list_post_ids(main, MAIN), [])
            post_id, marker = _allocate_post_id(main, MAIN, "test-job")
            self.assertEqual(post_id, POST)
            self.assertEqual(marker.parent, main)
            self.assertEqual(_post_result_dir(main, post_id, must_exist=False), main / POST)
            self.assertEqual(_post_default_config_path(main), main / "post_config.json")
            (main / post_id).mkdir()
            self.assertEqual(_list_post_ids(main, MAIN), [POST])
            _release_post_reservation(marker, "test-job")
            self.assertFalse(marker.exists())
            self.assertTrue((main / "post" / POST).is_dir())

    def test_post_conversion_and_both_viewer_routes_for_registered_robots(self):
        for variant in ("g1_29dof", "k1_22dof"):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                record = resolve_variant(variant, root=ROOT)
                robot = record.runtime_robot(ROOT)
                robot["mjcf"] = str(record.model_path)
                model = mujoco.MjModel.from_xml_path(str(record.model_path))
                pos, rot, dof = extract_output(model, model.qpos0, "xyzw")
                cfg = {"robot": robot, "source": {"sampling_rate_hz": 100}, "mappings": [],
                       "interframe_joint_velocity_limit": {"default_rad_s": 12.0}}
                rdir = root / "workspace/users/local_user/capsules" / CAPSULE / "retarget" / variant
                run = rdir / RUN
                main = run / MAIN
                post = main / POST
                post.mkdir(parents=True)
                motion = post / f"{POST}.npz"
                save_motion_npz(motion, {
                    "fps": 30.0, "root_pos": np.tile(pos, (3, 1)),
                    "root_rot": np.tile(rot, (3, 1)), "dof_pos": np.tile(dof, (3, 1)),
                    "source_frame_float": np.asarray([0., 10/3, 20/3]),
                    "source_frame_nearest": np.asarray([0, 3, 7]),
                }, joint_names=[mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j)
                                for j in range(model.njnt)
                                if model.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE],
                    root_rot_order="xyzw")
                post_cfg = post / f"{POST}_config.json"
                post_cfg.write_text(json.dumps(cfg), encoding="utf-8")
                (run / f"{RUN}_primary_config.json").write_text(json.dumps(cfg), encoding="utf-8")
                (main / f"{MAIN}_main_config.json").write_text(json.dumps(cfg), encoding="utf-8")
                (run / f"{RUN}_primary.npz").write_bytes(motion.read_bytes())
                (main / f"{MAIN}_main.npz").write_bytes(motion.read_bytes())
                before = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
                for stage in ("primary", "main", "post"):
                    payload = build_retarget_viewer_bytes(root, CAPSULE, variant, RUN,
                        stage=stage, main_id=MAIN, post_id=POST)
                    self.assertEqual(payload[:8], MAGIC)
                    length = struct.unpack_from("<I", payload, 12)[0]
                    header = json.loads(payload[16:16 + length])
                    self.assertEqual(header["stage"], stage)
                    self.assertEqual(header["frame_count"], 3)
                    self.assertEqual(header["fps"], 30.0)
                    self.assertEqual(len(header["foot_support_points"]), 8)
                    self.assertEqual(
                        [p["side"] for p in header["foot_support_points"]],
                        ["left"] * 4 + ["right"] * 4,
                    )
                    block = next(b for b in header["blocks"] if b["name"] == "foot_support_point_pos")
                    self.assertEqual(block["shape"], [3, 8, 3])
                    self.assertEqual(len(header["joint_names"]), len(dof))
                    self.assertEqual(
                        header["robot_skeleton"]["hide_parent_edges"],
                        robot["ui"]["skeleton"]["hide_parent_edges"],
                    )
                    self.assertEqual(len(header["robot_skeleton"]["parts"]),
                                     len(robot["ui"]["skeleton"]["parts"]))
                with patch("server.api.retarget_artifact_api.robot_dir", return_value=rdir), \
                     patch("server.api.retarget_viewer_api.robot_dir", return_value=rdir), \
                     patch("server.api.retarget_viewer_api.repo_root", return_value=root), \
                     patch("server.api.retarget_viewer_api.run_config_path", return_value=run / f"{RUN}_primary_config.json"), \
                     patch("server.retarget.viewer_data.generate_meva_viewer_bin", return_value=motion), \
                     patch("server.robot_viewer_launcher.launch_robot_viewer", return_value=42) as launch:
                    info = prepare_viewer(CAPSULE, RUN, main_id=MAIN, post_id=POST, robot_variant=variant)
                    self.assertEqual(info["available_stages"], ["meva", "primary", "main", "post"])
                    self.assertIn(f"post_id={POST}", info["sources"]["post"]["url"])
                    self.assertEqual(info["sources"]["post"]["joint_motion_limits"]["velocity"], cfg["interframe_joint_velocity_limit"])
                    browser = get_browser_robot_viewer_config(variant, record.manufacturer_id, record.robot_id,
                        capsule_id=CAPSULE, run_id=RUN, stage="post", main_id=MAIN, post_id=POST)
                    self.assertIn("stage=post", browser["motion_url"])
                    self.assertIn(f"post_id={POST}", browser["motion_url"])
                    response = get_retarget_viewer_file(CAPSULE, RUN, stage="post", main_id=MAIN,
                        post_id=POST, robot_variant=variant)
                    self.assertEqual(response.body[:8], MAGIC)
                    launch_registered_robot_viewer(variant, record.manufacturer_id, record.robot_id,
                        CAPSULE, RUN, stage="post", main_id=MAIN, post_id=POST)
                    self.assertEqual(launch.call_args.args[1], motion)
                    for invalid in ("new", "../escape", RUN + "-02-P01"):
                        with self.assertRaises(HTTPException) as error:
                            resolve_post_result_dir(CAPSULE, variant, RUN, MAIN, invalid)
                        self.assertEqual(error.exception.status_code, 400)
                    with self.assertRaises(HTTPException) as error:
                        resolve_post_result_dir(CAPSULE, variant, RUN, MAIN, MAIN + "-P99")
                    self.assertEqual(error.exception.status_code, 404)
                self.assertEqual(before, {p: p.read_bytes() for p in run.rglob("*") if p.is_file()})


if __name__ == "__main__":
    unittest.main()
