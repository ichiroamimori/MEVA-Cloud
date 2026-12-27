"""Exercise the model/MEVA boundary with isolated fixtures, never workspace."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import mujoco
import numpy as np
from fastapi import HTTPException

from server.api import retarget_robot_api as api
from server.robot_registry import (
    RobotRegistryError, public_catalog, resolve_variant, validate_retarget_config,
)
from server.robot_browser_viewer import browser_viewer_config
from server.retarget.retarget_profile import RetargetProfileError, resolve_retarget_profile
from server.retarget.robot_motion_viewer import RobotViewerModel
from server.retarget.robot_runtime_definition import (
    RobotRuntimeDefinitionError, load_robot_runtime_definition,
)

ROOT = Path(__file__).resolve().parents[2]


class ModelOnlyLoadingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        directory = self.root / "server/robots/test/robot"
        directory.mkdir(parents=True)
        self.directory = directory
        self.manifest_path = directory / "manifest.json"
        (directory / "robot.xml").write_text(
            '<mujoco><worldbody><body name="base"><freejoint/>'
            '<geom type="sphere" size=".1" mass="1"/>'
            '<body name="arm" pos="0 0 .2"><joint name="hinge" axis="0 1 0"/>'
            '<geom type="sphere" size=".05" mass="1"/>'
            '</body></body></worldbody></mujoco>', encoding="utf-8",
        )
        (directory.parent.parent / "robots.json").write_text(json.dumps({
            "schema_version": "1.0", "robots": [{
                "manufacturer_id": "test", "manufacturer_name": "Test",
                "robot_id": "robot", "robot_name": "Robot", "enabled": True,
                "manifest": "test/robot/manifest.json",
            }],
        }), encoding="utf-8")
        self.variant = {
            "id": "test_v1", "name": "Test", "dof": 1, "enabled": True,
            "model": {"format": "mjcf", "file": "robot.xml"},
            "root_body": "base", "floating_base": True,
            "initial_pose": {"type": "model_default"},
            "retarget_assets": {"meva_offsets": {
                "policy": "approved", "file": "missing_offsets.json", "sha256": "0" * 64,
            }},
            "retargeting": {"landmarks": {"pelvis_reference": {"body": "missing_body"}}},
        }
        self.save()

    def save(self):
        self.manifest_path.write_text(json.dumps({
            "schema_version": "1.0", "manufacturer": {"id": "test"},
            "robot": {"id": "robot"}, "variants": [self.variant],
        }), encoding="utf-8")

    def basic_record(self):
        return resolve_variant("test_v1", root=self.root, validate_meva=False)

    def test_missing_offset_does_not_block_catalog_browser_or_native_model(self):
        with self.assertRaisesRegex(RobotRegistryError, "Offset asset not found"):
            resolve_variant("test_v1", root=self.root)
        with patch.object(api, "repo_root", return_value=self.root):
            self.assertEqual(api.get_robot_catalog()["robots"][0]["robot_id"], "robot")
            result = api.get_browser_robot_viewer_config(
                robot_variant="test_v1", manufacturer="test", robot_id="robot",
            )
            self.assertEqual(result["model_path"], "robot.xml")
            response = api.get_browser_robot_viewer_asset(
                path="robot.xml", robot_variant="test_v1", manufacturer="test", robot_id="robot",
            )
            self.assertEqual(Path(response.path), self.directory / "robot.xml")
            with self.assertRaises(HTTPException):
                api.get_browser_robot_viewer_asset(
                    path="../manifest.json", robot_variant="test_v1", manufacturer="test", robot_id="robot",
                )
        viewer = RobotViewerModel.from_variant("test_v1", root=self.root)
        self.assertTrue(np.isfinite(viewer.data.xpos).all())

    def test_basic_record_cannot_bypass_retarget_asset_validation(self):
        record = self.basic_record()
        with self.assertRaises(RetargetProfileError):
            resolve_retarget_profile(record, profile_id="meva")
        with self.assertRaisesRegex(RobotRegistryError, "Offset asset not found"):
            validate_retarget_config(record, {
                "robot": {"manufacturer": "test", "model": "robot", "variant": "test_v1"},
                "mappings": [],
            })

    def test_basic_runtime_skips_only_meva_role_and_cannot_validate_config(self):
        robot = self.basic_record().runtime_robot(self.root)
        basic = load_robot_runtime_definition(self.root, robot, validate_meva=False)
        self.assertIsNone(basic.pelvis_reference)
        self.assertEqual(basic.output_joint_names, ("hinge",))
        with self.assertRaisesRegex(RobotRuntimeDefinitionError, "Model-only"):
            basic.validate_config({"mappings": []})
        with self.assertRaisesRegex(RobotRuntimeDefinitionError, "Pelvis reference body not found"):
            load_robot_runtime_definition(self.root, robot)

    def test_basic_mode_still_rejects_bad_robot_geometry(self):
        robot = self.basic_record().runtime_robot(self.root)
        invalid = []
        r = deepcopy(robot)
        r["retargeting"]["target_geometry"] = {"arm": {"type": "local_vector", "vector": [0, 0, 0]}}
        invalid.append(r)
        r = deepcopy(robot)
        r["retargeting"]["foot_contacts"] = {"robot_foot_to_ground_offset_m": 0}
        invalid.append(r)
        r = deepcopy(robot)
        r["root_body"] = "unknown"
        invalid.append(r)
        r = deepcopy(robot)
        r["dof"] = 99
        invalid.append(r)
        for index, candidate in enumerate(invalid):
            with self.subTest(index=index), self.assertRaises(RobotRuntimeDefinitionError):
                load_robot_runtime_definition(self.root, candidate, validate_meva=False)

    def test_browser_config_rejects_bad_geometry(self):
        self.variant["retargeting"]["target_geometry"] = {
            "arm": {"type": "local_vector", "vector": [0, 0, 0]},
        }
        self.save()
        with patch.object(api, "repo_root", return_value=self.root):
            with self.assertRaises(HTTPException) as caught:
                api.get_browser_robot_viewer_config(
                    robot_variant="test_v1", manufacturer="test", robot_id="robot",
                )
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("Zero-length", caught.exception.detail)

    def test_missing_model_is_not_ignored(self):
        self.variant["model"]["file"] = "absent.xml"
        self.save()
        with self.assertRaisesRegex(RobotRegistryError, "model file"):
            self.basic_record()

    def test_g1_k1_model_and_browser_contract_unchanged(self):
        self.assertEqual(public_catalog(ROOT), public_catalog(ROOT, validate_meva=False))
        for variant in ("g1_29dof", "k1_22dof"):
            with self.subTest(variant=variant):
                strict_record = resolve_variant(variant, root=ROOT)
                basic_record = resolve_variant(variant, root=ROOT, validate_meva=False)
                self.assertEqual(strict_record.runtime_robot(ROOT), basic_record.runtime_robot(ROOT))
                strict = load_robot_runtime_definition(ROOT, strict_record.runtime_robot(ROOT))
                basic = load_robot_runtime_definition(ROOT, basic_record.runtime_robot(ROOT), validate_meva=False)
                self.assertEqual(strict.orientations, basic.orientations)
                self.assertEqual(strict.foot_contacts, basic.foot_contacts)
                self.assertEqual(strict.output_joint_names, basic.output_joint_names)
                np.testing.assert_array_equal(strict.initial_qpos, basic.initial_qpos)
                for attribute in ("jnt_axis", "jnt_range", "body_pos", "body_quat"):
                    np.testing.assert_array_equal(getattr(strict.model, attribute), getattr(basic.model, attribute))
                left, right = mujoco.MjData(strict.model), mujoco.MjData(basic.model)
                for angle in (0, 0.1, -0.1):
                    left.qpos[:] = strict.initial_qpos
                    right.qpos[:] = basic.initial_qpos
                    # Apply exactly the same joint angles to both FK paths.
                    for j in range(strict.model.njnt):
                        if strict.model.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE:
                            left.qpos[strict.model.jnt_qposadr[j]] = angle
                            right.qpos[basic.model.jnt_qposadr[j]] = angle
                    mujoco.mj_forward(strict.model, left)
                    mujoco.mj_forward(basic.model, right)
                    np.testing.assert_array_equal(left.xpos, right.xpos)
                    np.testing.assert_array_equal(left.xmat, right.xmat)
                self.assertEqual(browser_viewer_config(strict_record), browser_viewer_config(basic_record))


if __name__ == "__main__":
    unittest.main()
