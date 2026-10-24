"""Numerical contracts for schema 2.0 Relative Contact (no IK assumptions)."""
from copy import deepcopy
import unittest

import numpy as np

from server.retarget.post_relative_contact import _parse_spec, generate_relative_contact_targets


class RelativeContactTests(unittest.TestCase):
    def spec(self, n=31, events=(15,), window=0, distance=0.30, **overrides):
        raw = dict(schema_version="2.0", generator="relative_contact", frame_space="output",
                   start_frame=0, end_frame=n - 1, release_distance_m=distance,
                   event_window_frames=window, first_ratio=0.5,
                   events=[e if isinstance(e, dict) else dict(frame=e) for e in events])
        raw.update(overrides)
        return _parse_spec(raw, source_frames=np.arange(n, dtype=float), frame_count=n)

    def targets(self, spec, separation=1.0, n=31):
        first = np.zeros((n, 3))
        second = first.copy()
        second[:, 0] = separation
        return generate_relative_contact_targets(first, second, spec)

    def test_time_windows_0_1_3_10(self):
        for window, expected in ((0, [1, 0]), (1, [1, .5, 0]),
                                 (3, [1, .75, .5, .25, 0]),
                                 (10, [1 - d / 11 for d in range(11)] + [0])):
            with self.subTest(window=window):
                result = self.targets(self.spec(window=window))
                np.testing.assert_allclose(result.time_weight[15:15 + len(expected)], expected)
                np.testing.assert_allclose(result.time_weight[15::-1][:len(expected)], expected)

    def test_absolute_distance_weights_and_final_max(self):
        distances = np.array([0, .05, .06, .15, .30, .31])
        first = np.zeros((31, 3))
        second = np.ones((31, 3))
        second[1:7] = np.column_stack((distances, np.zeros((6, 2))))
        result = generate_relative_contact_targets(first, second, self.spec())
        np.testing.assert_allclose(result.distance_weight[1:7], [1, 5/6, .8, .5, 0, 0])
        np.testing.assert_allclose(result.final_weight[1:7], result.distance_weight[1:7])
        # Independent time/distance cases: (0,.9), (.75,0), (.6,.8), (0,0).
        for window, offset, distance, expected in ((0, 2, .03, .9), (3, 1, .5, .75),
                                                  (4, 2, .06, .8), (0, 2, .5, 0)):
            result = self.targets(self.spec(window=window), separation=distance)
            self.assertAlmostEqual(result.final_weight[15 + offset], expected)

    def test_nearby_and_consecutive_events(self):
        result = self.targets(self.spec(n=121, events=(100, 102), window=10), n=121)
        np.testing.assert_allclose(result.final_weight[100:103], [1, 10/11, 1])
        self.assertEqual(result.nearest_event_frame[101], 100)
        result = self.targets(self.spec(n=121, events=(100, 101, 102)), n=121)
        np.testing.assert_array_equal(result.final_weight[100:103], 1)

    def test_still_close_and_abrupt_separation(self):
        close = self.targets(self.spec(window=1), separation=.03)
        self.assertAlmostEqual(close.final_weight[20], .9)
        separated = self.targets(self.spec(window=3), separation=1)
        self.assertEqual(separated.final_weight[15], 1)
        self.assertEqual(separated.final_weight[16], .75)
        self.assertEqual(separated.final_weight[19], 0)

    def test_boundaries_zero_even_when_points_remain_close(self):
        result = self.targets(self.spec(start_frame=4, end_frame=26, window=100), separation=.01)
        np.testing.assert_array_equal(result.final_weight[:5], 0)
        np.testing.assert_array_equal(result.final_weight[26:], 0)
        np.testing.assert_array_equal(result.first_correction[:5], 0)
        np.testing.assert_array_equal(result.second_correction[26:], 0)
        self.assertGreater(result.final_weight[5], 0)

    def test_framewise_full_correction_and_ratio(self):
        first = np.arange(93, dtype=float).reshape(31, 3) / 100
        second = first + np.column_stack((np.linspace(.03, .3, 31), np.zeros((31, 2))))
        for ratio in (0, .5, 1):
            result = generate_relative_contact_targets(first, second, self.spec(first_ratio=ratio))
            np.testing.assert_allclose(result.first_full_correction, (1 - ratio) * (second - first))
            np.testing.assert_allclose(result.second_full_correction, ratio * (first - second))
            np.testing.assert_allclose(result.first_target[15], ratio * first[15] + (1-ratio) * second[15])
            np.testing.assert_allclose(result.first_target[15], result.second_target[15])
            np.testing.assert_allclose(result.first_target[0], first[0])
        # An explicit zero override must survive parsing; only scalar ratio interpolates.
        spec = self.spec(events=[dict(frame=10), dict(frame=20, first_ratio=0)], first_ratio=1)
        result = generate_relative_contact_targets(first, second, spec)
        np.testing.assert_allclose(result.first_ratio[[1, 10, 15, 20, 29]], [1, 1, .5, 0, 0])

    def test_time_varying_global_translation_and_rotation(self):
        rng = np.random.default_rng(42)
        first = rng.normal(size=(31, 3))
        second = first + rng.normal(scale=.1, size=(31, 3))
        angle = np.linspace(0, 2, 31)
        rotation = np.zeros((31, 3, 3))
        rotation[:, 0, 0] = rotation[:, 1, 1] = np.cos(angle)
        rotation[:, 1, 0] = np.sin(angle)
        rotation[:, 0, 1] = -np.sin(angle)
        rotation[:, 2, 2] = 1
        rotate = lambda p: np.einsum("fij,fj->fi", rotation, p)
        translation = rng.normal(size=(31, 3))
        spec = self.spec(window=3)
        original = generate_relative_contact_targets(first, second, spec)
        transformed = generate_relative_contact_targets(rotate(first) + translation, rotate(second) + translation, spec)
        np.testing.assert_allclose(transformed.point_distance_m, original.point_distance_m, atol=1e-14)
        np.testing.assert_allclose(transformed.final_weight, original.final_weight, atol=1e-14)
        for label in ("first", "second"):
            np.testing.assert_allclose(getattr(transformed, label + "_correction"),
                                       rotate(getattr(original, label + "_correction")), atol=1e-14)
            np.testing.assert_allclose(getattr(transformed, label + "_target"),
                                       rotate(getattr(original, label + "_target")) + translation, atol=1e-14)

    def test_schema_migration_and_required_parameters(self):
        for fields in (dict(schema_version="1.1"), dict(schema_version="9"),
                       dict(generator="clap"), dict(generator=None),
                       dict(release_distance_m=None), dict(event_window_frames=None)):
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, "schema_version=.*2.0"):
                self.spec(**fields)
        for distance in (0, -1, float("nan"), float("inf"), True, "0.3"):
            with self.subTest(distance=distance), self.assertRaisesRegex(ValueError, "release_distance_m"):
                self.spec(distance=distance)
        for window in (-1, 1.5, True, "10"):
            with self.subTest(window=window), self.assertRaisesRegex(ValueError, "event_window_frames"):
                self.spec(window=window)

    def test_source_mapping_output_window_and_duplicate_rejection(self):
        raw = dict(schema_version="2.0", generator="relative_contact", frame_space="source",
                   start_frame=0, end_frame=100, release_distance_m=.3, event_window_frames=1,
                   events=[dict(frame=50)])
        spec = _parse_spec(raw, source_frames=np.arange(31) * (100/30), frame_count=31)
        result = self.targets(spec)
        self.assertEqual(spec.events[0].output_frame, 15)
        np.testing.assert_allclose(result.time_weight[15:18], [1, .5, 0])
        duplicate = deepcopy(raw)
        duplicate["events"].append(dict(frame=51))
        with self.assertRaisesRegex(ValueError, "same output frame"):
            _parse_spec(duplicate, source_frames=np.arange(31) * (100/30), frame_count=31)
        for events in ((0,), (30,)):
            with self.assertRaisesRegex(ValueError, "strictly inside"):
                self.spec(events=events)


if __name__ == "__main__":
    unittest.main()
