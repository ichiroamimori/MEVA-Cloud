"""Integration checks against the supplied take5 binary data."""
import csv
from pathlib import Path
import struct
import tempfile
import unittest

from server.neon.converter import export_neon

ROOT = Path(__file__).resolve().parents[2]
RECORDING = ROOT / "workspace/users/local_user/capsules/2610230001/sources/neon_2026-10-23-11-34-22"


@unittest.skipUnless(RECORDING.is_dir(), "take5 fixture not available")
class ExportIntegrationTest(unittest.TestCase):
    def test_csv_matches_every_raw_sample(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            result = export_neon(RECORDING, temp)
            with result.gaze_path.open(newline="", encoding="utf-8") as f:
                gaze = list(csv.DictReader(f))
            times = list(struct.iter_unpack("<q", (RECORDING / "gaze ps1.time").read_bytes()))
            points = list(struct.iter_unpack("<ff", (RECORDING / "gaze ps1.raw").read_bytes()))
            self.assertEqual(len(gaze), 4417)
            self.assertEqual(len(gaze), len(points))
            for row, (timestamp,), (x, y) in zip(gaze, times, points, strict=True):
                self.assertEqual(int(row["timestamp [ns]"]), timestamp)
                self.assertEqual(float(row["gaze x [px]"]), x)
                self.assertEqual(float(row["gaze y [px]"]), y)
            with result.imu_path.open(newline="", encoding="utf-8") as f:
                imu = list(csv.DictReader(f))
            samples = list(struct.iter_unpack("<q10f", (RECORDING / "imu ps1.raw").read_bytes()))
            self.assertEqual(len(imu), 2558)
            columns = ["gyro x [deg/s]", "gyro y [deg/s]", "gyro z [deg/s]",
                       "acceleration x [g]", "acceleration y [g]", "acceleration z [g]"]
            for row, sample in zip(imu, samples, strict=True):
                self.assertEqual(int(row["timestamp [ns]"]), sample[0])
                self.assertEqual([float(row[key]) for key in columns], list(sample[1:7]))
            original = result.gaze_path.read_bytes()
            with self.assertRaises(FileExistsError):
                export_neon(RECORDING, temp)
            self.assertEqual(result.gaze_path.read_bytes(), original)

    def test_invalid_folder_does_not_create_output(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            output = Path(temp) / "output"
            with self.assertRaises(ValueError):
                export_neon(temp, output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
