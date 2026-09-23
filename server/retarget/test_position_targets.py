from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

import mujoco
import mink
import numpy as np

from server.retarget.position_targets import (
    BodyPointPositionTask,
    PositionTargetDefinition,
    load_position_target_table,
    position_target_arrays,
    write_position_target_csv,
)


class PositionTargetsTest(unittest.TestCase):
    def test_origin_is_explicit_and_requires_zero_local_position(self):
        definition = PositionTargetDefinition(
            body_name="body", point_name="origin", local_position=np.zeros(3)
        )
        arrays = position_target_arrays([definition], np.zeros((2, 1, 3)))
        table = load_position_target_table(arrays, expected_frames=2)
        self.assertEqual(table.definitions[0].key, ("body", "origin"))
        with self.assertRaises(ValueError):
            position_target_arrays([
                PositionTargetDefinition(
                    body_name="body",
                    point_name="origin",
                    local_position=np.asarray([0.0, 0.0, 0.1]),
                )
            ], np.zeros((1, 1, 3)))

    def test_csv_is_long_form_frame_body_point_xyz(self):
        definitions = (
            PositionTargetDefinition("left_foot", "CA", np.asarray([0.0, 0.0, 0.0])),
            PositionTargetDefinition("left_hand", "origin", np.zeros(3)),
        )
        xyz = np.asarray([
            [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]],
            [[1.1, 2.1, 3.1], [4.1, 5.1, 6.1]],
        ])
        table = load_position_target_table(position_target_arrays(definitions, xyz))
        with tempfile.TemporaryDirectory() as directory:
            path = write_position_target_csv(
                Path(directory) / "targets.csv",
                frame=np.asarray([10, 11]),
                table=table,
            )
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.reader(stream))
        self.assertEqual(rows[0], ["frame", "body", "point", "x", "y", "z"])
        self.assertEqual(rows[1][:3], ["10", "left_foot", "CA"])
        self.assertEqual(rows[2][:3], ["10", "left_hand", "origin"])
        self.assertEqual(len(rows), 5)

    def test_body_point_task_supports_independent_xyz_cost(self):
        model = mujoco.MjModel.from_xml_string("""
        <mujoco>
          <worldbody>
            <body name="root" pos="0 0 0">
              <freejoint/>
              <geom type="sphere" size="0.01" mass="1"/>
            </body>
          </worldbody>
        </mujoco>
        """)
        configuration = mink.Configuration(model)
        task = BodyPointPositionTask(
            model,
            body_name="root",
            point_name="origin",
            local_position=np.zeros(3),
            cost=np.asarray([0.0, 2.0, 5.0]),
        )
        task.set_target(np.asarray([1.0, 2.0, 3.0]))
        np.testing.assert_allclose(task.cost, [0.0, 2.0, 5.0])
        np.testing.assert_allclose(task.compute_error(configuration), [-1.0, -2.0, -3.0])
        self.assertEqual(task.compute_jacobian(configuration).shape, (3, model.nv))


if __name__ == "__main__":
    unittest.main()
