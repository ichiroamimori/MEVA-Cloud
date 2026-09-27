from pathlib import Path
import tempfile
import unittest

import numpy as np

from server.retarget.special_coordinate_targets import ground_contact_targets
from server.retarget.post_target import _ground_contact_source


class SpecialCoordinateTests(unittest.TestCase):
    def test_ground_contact_uses_sensor_selection_and_config_preserving_xy_and_shape(self):
        xyz = np.zeros((2, 4, 3))
        xyz[:, :, :2] = np.arange(16).reshape(2, 4, 2)
        xyz[:, :, 2] = [[.1, .2, .3, .4], [.3, .4, .1, .2]]
        args = (xyz, ["CA_ypos", "CA_yneg", "FF_ypos", "FF_yneg"], [.5, .5], [1., 1.])
        result, indices, raw, _, corrected = ground_contact_targets(
            *args, fps=30, smoothing_ms=0, min_offset=0, max_offset=1, power_number=1)
        np.testing.assert_array_equal(indices, [0, 2])
        np.testing.assert_allclose(raw, [.5, 1.])
        np.testing.assert_allclose(corrected, [.5, 1.])
        np.testing.assert_allclose(result[:, :, :2], xyz[:, :, :2])
        np.testing.assert_allclose(result[:, :, 2].min(axis=1), [.05, 0])
        np.testing.assert_allclose(np.diff(result[:, :, 2]), np.diff(xyz[:, :, 2]))
        changed, *_ = ground_contact_targets(
            *args, fps=30, smoothing_ms=0, min_offset=0, max_offset=1, power_number=2)
        self.assertAlmostEqual(changed[0, :, 2].min(), .075)

    def test_old_main_reads_primary_channels_without_migration_and_checks_timeline(self):
        with tempfile.TemporaryDirectory() as directory:
            primary = Path(directory) / "2609090002"
            main = primary / "2609090002-01"
            main.mkdir(parents=True)
            timeline = {"source_frame_float": np.array([0., 10/3]),
                        "source_frame_nearest": np.array([0, 3]), "target_fps": np.array(30.)}
            channels = {f"gcp_{side}_{part}": np.array([0., 1.])
                        for side in ("left", "right") for part in ("ca", "ff")}
            path = primary / "2609090002_primary_target.npz"
            np.savez(path, **timeline, **channels)
            before = path.read_bytes()
            result = _ground_contact_source(timeline, main / "main_target.npz")
            np.testing.assert_array_equal(result["gcp_left_ca"], [0., 1.])
            self.assertEqual(before, path.read_bytes())
            with self.assertRaisesRegex(ValueError, "timelines differ"):
                _ground_contact_source(dict(timeline, target_fps=np.array(60.)), main / "main_target.npz")
            with self.assertRaisesRegex(ValueError, "requires raw CA/FF"):
                _ground_contact_source(timeline, Path(directory) / "missing" / "main_target.npz")


if __name__ == "__main__":
    unittest.main()
