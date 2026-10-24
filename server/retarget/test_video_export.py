from fractions import Fraction
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from server.retarget.robot_motion_viewer import MotionData, load_viewer_motion
from server.retarget.video_export import camera_target, probe_video, sample_motion


class VideoExportTest(unittest.TestCase):
    def motion(self, count=300, fps=30):
        return MotionData(
            Path("test.npz"), fps, np.column_stack([np.arange(count), np.zeros((count, 2))]),
            np.tile([1., 0., 0., 0.], (count, 1)), np.arange(count, dtype=float)[:, None],
            "wxyz", ("joint",), None,
        )

    def test_same_rate_inclusive_boundaries_and_ten_seconds(self):
        source = self.motion(400)
        output, positions, duration = sample_motion(source, 100, 399, Fraction(30))
        self.assertEqual(output.frame_count, 300)
        self.assertEqual(duration, 10)
        np.testing.assert_array_equal(positions, np.arange(100, 400))
        np.testing.assert_array_equal(output.root_pos, source.root_pos[100:400])

    def test_upsampling_preserves_duration_and_holds_final_pose(self):
        output, positions, duration = sample_motion(self.motion(2), 0, 1, Fraction(60))
        self.assertEqual(output.frame_count, 4)
        self.assertEqual(duration, Fraction(2, 30))
        np.testing.assert_allclose(positions, [0, .5, 1, 1])
        np.testing.assert_allclose(output.dof_pos[:, 0], positions)

    def test_rational_rate_duration_error_is_less_than_one_frame(self):
        rate = Fraction(30000, 1001)
        output, _, duration = sample_motion(self.motion(100, 100), 0, 99, rate)
        error = Fraction(output.frame_count, 1) / rate - duration
        self.assertGreaterEqual(error, 0)
        self.assertLess(error, 1 / rate)

    def test_antipodal_rotations_do_not_spin(self):
        motion = self.motion(2)
        motion.root_rot[1] *= -1
        output, _, _ = sample_motion(motion, 0, 1, Fraction(60))
        np.testing.assert_allclose(np.abs(output.root_rot[:, 0]), 1)
        np.testing.assert_allclose(output.root_rot[:, 1:], 0)

    def test_follow_is_xy_only_and_does_not_depend_on_previous_calls(self):
        initial = np.array([1., 2., 3.])
        np.testing.assert_allclose(camera_target(initial, [0, 0, 1], [4, 5, 9], "follow_xy"), [5, 7, 3])
        np.testing.assert_allclose(camera_target(initial, [0, 0, 1], [4, 5, 9], "world_fixed"), initial)
        np.testing.assert_allclose(initial, [1, 2, 3])

    def test_minimal_reader_never_loads_unused_object_diagnostics(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "motion.npz"
            motion = self.motion(2)
            np.savez_compressed(path, fps=30., root_pos=motion.root_pos, root_rot=motion.root_rot,
                                root_rot_order="wxyz", dof_pos=motion.dof_pos,
                                joint_names=["joint"], dof_acc=np.array([{}], dtype=object))
            loaded = load_viewer_motion(path, minimal=True)
            self.assertEqual(loaded.frame_count, 2)
            # The default reader still rejects object arrays; the opt-in reader skips them.
            with self.assertRaises(ValueError):
                load_viewer_motion(path)

    def test_invalid_range_rejected(self):
        for start, end in [(-1, 2), (2, 1), (0, 300)]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                sample_motion(self.motion(), start, end, Fraction(30))

    def test_single_frame_selection_is_held_when_upsampling(self):
        output, positions, duration = sample_motion(self.motion(10), 7, 7, Fraction(60))
        self.assertEqual(output.frame_count, 2)
        self.assertEqual(duration, Fraction(1, 30))
        np.testing.assert_allclose(positions, [7, 7])

    def test_video_validation_rejects_missing_frames_wrong_duration_and_audio(self):
        base = {"codec_name": "h264", "pix_fmt": "yuv420p", "width": 1280, "height": 720,
                "nb_read_frames": "300", "avg_frame_rate": "30/1", "time_base": "1/15360",
                "duration": "10.000000"}
        cases = [dict(base, nb_read_frames="299"), dict(base, duration="9.966667"),
                 dict(base, pix_fmt="yuv444p"), dict(base, avg_frame_rate="60/1")]
        with patch("server.retarget.video_export.subprocess.run") as run:
            for invalid in cases:
                with self.subTest(stream=invalid):
                    run.return_value.stdout = json.dumps({"streams": [invalid]})
                    with self.assertRaises(ValueError):
                        probe_video("ffprobe", Path("test.mp4"), 300, Fraction(30), 1280, 720)
            run.return_value.stdout = json.dumps({"streams": [base, {"codec_type": "audio"}]})
            with self.assertRaises(ValueError):
                probe_video("ffprobe", Path("test.mp4"), 300, Fraction(30), 1280, 720)


if __name__ == "__main__":
    unittest.main()
