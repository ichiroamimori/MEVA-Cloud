from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

from server.retarget.ik_solver import IKSequenceResult
from server.retarget.primary_retarget import (
    _load_primary_checkpoint,
    _target_content_sha256,
    _write_primary_checkpoint,
)


class PrimaryCheckpointTests(unittest.TestCase):
    def test_checkpoint_round_trip_uses_target_array_contents(self) -> None:
        cfg = {
            "output": {"run_id": "test", "overwrite_existing": False},
            "solver": {"max_iterations": 10},
        }
        diagnostics = [
            (100, 0.0, 0.1, 2, True, 0.01),
            (103, 0.0, 0.2, 3, False, 0.02),
        ]
        collision_rows = [
            {
                "was_blocked": False,
                "collision_blocked": False,
                "blocked_iterations": 0,
                "final_step_scale": 1.0,
                "final_gain": 0.2,
                "final_max_joint_delta_deg": 0.01 + index * 0.01,
                "final_max_target_error": 0.1 + index * 0.1,
            }
            for index in range(2)
        ]
        result = IKSequenceResult(
            qpos=np.arange(12, dtype=np.float64).reshape(2, 6),
            diagnostics=diagnostics,
            diagnostic_rows=[],
            diagnostic_values_by_key={"target": [0.1, 0.2]},
            iteration_diagnostic_values=None,
            iteration_joint_deltas=None,
            iteration_joint_delta_rows=None,
            acceleration_soft_limit_rows=None,
            diagnostic_hinges=None,
            collision_backtracking_rows=collision_rows,
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first_target = root / "first.npz"
            second_target = root / "second.npz"
            arrays = {
                "frame": np.arange(5, dtype=np.int32),
                "value": np.linspace(0.0, 1.0, 5),
            }
            np.savez_compressed(first_target, **arrays)
            np.savez_compressed(second_target, **arrays)
            first_hash = _target_content_sha256(first_target)
            self.assertEqual(first_hash, _target_content_sha256(second_target))

            checkpoint = root / "checkpoint.npz"
            _write_primary_checkpoint(
                checkpoint, cfg=cfg, target_sha256=first_hash,
                completed=2, result=result,
            )
            loaded = _load_primary_checkpoint(
                checkpoint, cfg=cfg, target_sha256=first_hash,
                diagnostic_keys=["target"], frame_count=5,
            )

        self.assertIsNotNone(loaded)
        assert loaded is not None
        np.testing.assert_array_equal(result.qpos, loaded.qpos)
        self.assertEqual(diagnostics, loaded.diagnostics)
        self.assertEqual({"target": [0.1, 0.2]}, loaded.diagnostic_values_by_key)
        self.assertEqual(2, len(loaded.collision_backtracking_rows))


if __name__ == "__main__":
    unittest.main()
