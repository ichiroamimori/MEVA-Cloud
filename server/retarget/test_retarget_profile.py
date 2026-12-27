from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import unittest

from server.robot_registry import resolve_variant, variant_retargeting_metadata
from server.retarget.retarget_profile import resolve_retarget_profile, RetargetProfileError
from server.retarget.robot_runtime_definition import load_robot_runtime_definition

ROOT = Path(__file__).resolve().parents[2]


class RetargetProfileTests(unittest.TestCase):
    def record(self, variant="g1_29dof"):
        record = resolve_variant(variant, root=ROOT)
        return replace(record, variant=deepcopy(record.variant))

    def test_g1_k1_match_existing_runtime_and_asset_references(self):
        for variant in ("g1_29dof", "k1_22dof"):
            with self.subTest(variant=variant):
                record = self.record(variant)
                before = deepcopy(record.variant)
                runtime = load_robot_runtime_definition(ROOT, record.runtime_robot(ROOT))
                profile = resolve_retarget_profile(record, profile_id="meva")
                self.assertEqual(profile.pelvis_body, runtime.pelvis_reference.body_name)
                self.assertEqual(profile.pelvis_local_position, runtime.pelvis_reference.local_position)
                self.assertEqual(profile.offset_asset.policy, record.meva_offset_policy)
                self.assertEqual(profile.offset_asset.path, record.approved_meva_offset_path)
                self.assertEqual(profile.offset_asset.sha256, record.approved_meva_offset_sha256)
                self.assertEqual(profile.offset_asset.hash_algorithm, record.approved_meva_offset_hash_algorithm)
                self.assertEqual(profile.legacy_retargeting, variant_retargeting_metadata(record))
                self.assertEqual(record.variant, before)
                expected = []
                for side in ("left", "right"):
                    for point in before["retargeting"]["foot_contacts"][side]["support_points"]:
                        expected.append((side, point["name"], side + ("_ca" if point["name"].startswith("CA") else "_ff")))
                self.assertEqual([(c.side, c.point_name, c.channel) for c in profile.contact_channels], expected)

    def test_legacy_fallback_missing_and_none_are_distinct(self):
        record = self.record()
        record.variant.pop("retargeting")
        record.variant.pop("retarget_assets")
        profile = resolve_retarget_profile(record, profile_id="meva")
        self.assertEqual(profile.pelvis_body, "pelvis")
        self.assertEqual(profile.pelvis_local_position, (0, 0, 0))
        self.assertEqual(profile.contact_channels, ())
        self.assertEqual(profile.offset_asset.policy, "missing")
        record.variant["retarget_assets"] = {"meva_offsets": {"policy": "none"}}
        profile = resolve_retarget_profile(record, profile_id="meva")
        self.assertEqual(profile.offset_asset.policy, "none")
        self.assertIsNone(profile.offset_asset.path)

    def test_snapshots_do_not_mutate_registry_or_other_resolutions(self):
        record = self.record()
        first = resolve_retarget_profile(record, profile_id="meva")
        first.legacy_retargeting["landmarks"].clear()
        second = resolve_retarget_profile(record, profile_id="meva")
        self.assertIn("pelvis_reference", second.legacy_retargeting["landmarks"])

    def test_bad_profiles_and_declarations_fail_explicitly(self):
        record = self.record()
        for profile_id in (None, "", "other", "../meva"):
            with self.subTest(profile_id=profile_id), self.assertRaises(RetargetProfileError):
                resolve_retarget_profile(record, profile_id=profile_id)
        record.variant["robot_semantics"] = {}
        with self.assertRaises(RetargetProfileError):
            resolve_retarget_profile(record, profile_id="meva")

    def test_bad_legacy_metadata_is_not_silently_repaired(self):
        for field in ("landmarks", "foot_contacts"):
            record = self.record()
            record.variant["retargeting"][field] = {}
            with self.subTest(field=field), self.assertRaises(RetargetProfileError):
                resolve_retarget_profile(record, profile_id="meva")
        record = self.record()
        points = record.variant["retargeting"]["foot_contacts"]["left"]["support_points"]
        points[0]["name"] = "unknown"
        with self.assertRaises(RetargetProfileError):
            resolve_retarget_profile(record, profile_id="meva")

    def test_unsafe_missing_and_invalid_asset_references_fail(self):
        for field, value in (("file", "../outside.json"), ("file", "missing.json"),
                             ("sha256", "bad"), ("hash_algorithm", "unknown")):
            record = self.record()
            record.variant["retarget_assets"]["meva_offsets"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(RetargetProfileError):
                resolve_retarget_profile(record, profile_id="meva")


if __name__ == "__main__":
    unittest.main()
