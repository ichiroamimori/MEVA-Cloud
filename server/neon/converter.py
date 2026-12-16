"""Export native Neon gaze and six-axis IMU data for downstream integration."""
from __future__ import annotations

import argparse
import csv
import shutil
from dataclasses import dataclass
from pathlib import Path
import tempfile

import numpy as np
import pupil_labs.neon_recording as nr


@dataclass(frozen=True)
class ExportResult:
    recording_id: str
    gaze_path: Path
    imu_path: Path
    gaze_rows: int
    imu_rows: int


def _validate(name, timestamps, values):
    if timestamps.ndim != 1 or timestamps.dtype.kind not in "iu":
        raise ValueError(f"{name}: expected integer nanosecond timestamps")
    if len(timestamps) == 0:
        raise ValueError(f"{name}: stream is empty")
    if len(timestamps) != len(values):
        raise ValueError(f"{name}: sample/timestamp count mismatch")
    if np.any(timestamps[1:] <= timestamps[:-1]):
        raise ValueError(f"{name}: timestamps must be strictly increasing")
    if not np.isfinite(values).all():
        raise ValueError(f"{name}: non-finite sensor values found; no samples were dropped")


def _write_csv(path, header, timestamps, values):
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(header)
        for timestamp, sample in zip(timestamps, values, strict=True):
            # Never stack timestamps with floats: that loses nanosecond precision.
            writer.writerow([int(timestamp), *(float(value) for value in sample)])


def export_neon(recording_dir: str | Path, output_dir: str | Path) -> ExportResult:
    """Export two CSVs without resampling, axis rotation, or time alignment.

    Existing output files are refused. Input is the native recording directory
    containing info.json, not its parent. Exceptions propagate to the caller.
    """
    recording_dir = Path(recording_dir).resolve()
    output_dir = Path(output_dir).resolve()
    if not (recording_dir / "info.json").is_file():
        raise ValueError(f"Native recording folder must contain info.json: {recording_dir}")
    gaze_path, imu_path = output_dir / "gaze.csv", output_dir / "imu.csv"
    for path in (gaze_path, imu_path):
        if path.exists():
            raise FileExistsError(f"Output already exists; choose another directory: {path}")

    recording = nr.open(recording_dir)
    try:
        gaze = recording.gaze
        imu = recording.imu
        gaze_time = np.asarray(gaze.time)
        gaze_values = np.asarray(gaze.point)
        imu_time = np.asarray(imu.time)
        imu_values = np.column_stack((imu.angular_velocity, imu.acceleration))
        if gaze_values.shape != (len(gaze_time), 2):
            raise ValueError("gaze: expected two coordinates per sample")
        if imu_values.shape != (len(imu_time), 6):
            raise ValueError("imu: expected six axes per sample")
        _validate("gaze", gaze_time, gaze_values)
        _validate("imu", imu_time, imu_values)
        result = ExportResult(str(recording.info["recording_id"]), gaze_path,
                              imu_path, len(gaze_time), len(imu_time))
        output_dir.mkdir(parents=True, exist_ok=True)
        # Finish both exports before publishing either file.
        with tempfile.TemporaryDirectory(prefix=".neon-", dir=output_dir) as tmp:
            staged = Path(tmp)
            _write_csv(staged / "gaze.csv",
                       ["timestamp [ns]", "gaze x [px]", "gaze y [px]"],
                       gaze_time, gaze_values)
            _write_csv(staged / "imu.csv",
                       ["timestamp [ns]", "gyro x [deg/s]", "gyro y [deg/s]",
                        "gyro z [deg/s]", "acceleration x [g]",
                        "acceleration y [g]", "acceleration z [g]"],
                       imu_time, imu_values)
            # Exclusive creation also protects against concurrent exporters.
            created = []
            try:
                for target in (gaze_path, imu_path):
                    with target.open("xb") as destination:
                        created.append(target)
                        with (staged / target.name).open("rb") as source:
                            shutil.copyfileobj(source, destination)
            except BaseException:
                for target in created:
                    target.unlink(missing_ok=True)
                raise
        return result
    finally:
        recording.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording_dir", type=Path, help="Native Neon folder containing info.json")
    parser.add_argument("-o", "--output-dir", required=True, type=Path,
                        help="Output folder (existing CSVs are not overwritten)")
    args = parser.parse_args()
    try:
        result = export_neon(args.recording_dir, args.output_dir)
    except (OSError, ValueError, AttributeError) as error:
        parser.exit(1, f"Export failed: {error}\n")
    print(f"Recording: {result.recording_id}")
    print(f"Gaze: {result.gaze_rows} rows -> {result.gaze_path}")
    print(f"IMU:  {result.imu_rows} rows -> {result.imu_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
