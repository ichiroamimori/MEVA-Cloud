from __future__ import annotations

import json
import unittest
from pathlib import Path

from fastapi import FastAPI

from server.api.retarget_api import router
from server.api.retarget_config_api import (
    AnalyticJointDetectionRequest,
    _blank_primary_config,
    detect_analytic_joint_target,
)
from server.api.retarget_robot_api import _runtime_robot_config
from server.robot_registry import resolve_variant, validate_retarget_config


EXPECTED_ROUTES = {
    ("GET", "/api/retarget/robots"),
    ("POST", "/api/retarget/robots/viewer/launch"),
    ("GET", "/api/retarget/robots/viewer/browser/config"),
    ("GET", "/api/retarget/robots/viewer/browser/asset"),
    ("GET", "/api/retarget/configs"),
    ("GET", "/api/retarget/configs/load"),
    ("POST", "/api/retarget/configs"),
    ("POST", "/api/retarget/configs/publish-workspace"),
    ("POST", "/api/retarget/configs/archive"),
    ("POST", "/api/retarget/configs/replace-standard"),
    ("POST", "/api/retarget/analytic-joint-target/detect"),
    ("GET", "/api/retarget/context"),
    ("GET", "/api/retarget/data-management"),
    ("POST", "/api/retarget/data-management/delete"),
    ("GET", "/api/retarget/viewer/validation"),
    ("GET", "/api/retarget/viewer/file/validation"),
    ("GET", "/api/retarget/main-targets/file"),
    ("GET", "/api/retarget/main-config"),
    ("POST", "/api/retarget/main/default"),
    ("GET", "/api/retarget/run-config"),
    ("POST", "/api/retarget/default"),
    ("POST", "/api/retarget/run-start"),
    ("POST", "/api/retarget/main/run-start"),
    ("GET", "/api/retarget/post/config"),
    ("POST", "/api/retarget/post/default"),
    ("POST", "/api/retarget/post/run-start"),
    ("GET", "/api/retarget/video/sources"),
    ("POST", "/api/retarget/video/jobs"),
    ("GET", "/api/retarget/video/jobs/{job_id}/download"),
    ("GET", "/api/retarget/compute-backend"),
    ("GET", "/api/retarget/main/file"),
    ("GET", "/api/retarget/job/{job_id}"),
    ("POST", "/api/retarget/job/{job_id}/cancel"),
    ("POST", "/api/retarget/viewer/prepare"),
    ("GET", "/api/retarget/viewer/file/main-input"),
    ("GET", "/api/retarget/viewer/file/primary-post"),
    ("GET", "/api/retarget/viewer/file/retarget"),
    ("GET", "/api/retarget/viewer/file/meva"),
    ("POST", "/api/retarget/run"),
}


class RetargetApiContractTests(unittest.TestCase):
    def test_public_route_methods_and_paths_are_stable(self) -> None:
        app = FastAPI()
        app.include_router(router)

        def effective_routes(routes):
            for route in routes:
                candidates = getattr(route, "effective_candidates", None)
                if candidates is not None:
                    yield from effective_routes(candidates())
                else:
                    yield route

        actual = {
            (method, route.path)
            for route in effective_routes(app.routes)
            for method in (getattr(route, "methods", None) or set())
            if method not in {"HEAD", "OPTIONS"}
            and route.path.startswith("/api/retarget")
        }
        self.assertEqual(actual, EXPECTED_ROUTES)

    def test_variant_without_standard_config_gets_robot_neutral_blank_config(self) -> None:
        root = Path(__file__).resolve().parents[1]
        variant = resolve_variant("k1_22dof", root=root)
        config = _runtime_robot_config(_blank_primary_config(variant), variant)
        self.assertEqual(config["robot"]["manufacturer"], "booster")
        self.assertEqual(config["robot"]["variant"], "k1_22dof")
        self.assertEqual(config["mappings"], [])
        self.assertEqual(config["analytic_joint_target"]["joint_weights"], {})
        self.assertEqual(config["interframe_joint_acceleration_limit"]["overrides"], {})
        self.assertEqual(
            config["interframe_joint_acceleration_limit"]["default_rad_s2"],
            220.0,
        )
        validate_retarget_config(variant, config)

    def test_analytic_joint_detection_endpoint_uses_runtime_model(self) -> None:
        root = Path(__file__).resolve().parents[1]
        config_path = (
            root / "server" / "retarget_assets" / "configs" / "meva"
            / "unitree" / "g1_29dof" / "primary_standard.json"
        )
        config = json.loads(config_path.read_text(encoding="utf-8"))
        result = detect_analytic_joint_target(AnalyticJointDetectionRequest(
            manufacturer="unitree", robot_variant="g1_29dof", config=config
        ))
        self.assertIn("left_shoulder_pitch_joint", result["target_joints"])
        self.assertIn("left_shoulder_roll_joint", result["target_joints"])
        self.assertNotIn("left_shoulder_yaw_joint", result["target_joints"])
        self.assertIn("left_shoulder_yaw_joint", result["axial_joints"])


if __name__ == "__main__":
    unittest.main()
