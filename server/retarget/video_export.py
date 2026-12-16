"""Offline Native MuJoCo video PoC; does not run IK or change source artifacts."""
from __future__ import annotations

import argparse
import csv
from dataclasses import replace
from datetime import datetime, timezone
from fractions import Fraction
import json
import math
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

import mujoco
import numpy as np

from server.content_hash import sha256_file
from server.robot_browser_viewer import browser_viewer_asset_paths
from server.retarget.robot_motion_viewer import MotionData, RobotViewerModel, load_viewer_motion
from server.retarget.tools.quaternion_slerp import quaternion_slerp_resample


def exporter_sha256():
    path = Path(__file__)
    if getattr(sys, "frozen", False):
        return path.with_suffix(".sha256").read_text(encoding="ascii").strip()
    return sha256_file(path)


def sample_motion(motion: MotionData, start: int, end: int, fps: Fraction):
    """Inclusive input interval, CFR output, final input pose held to interval end."""
    if fps <= 0 or not 0 <= start <= end < motion.frame_count:
        raise ValueError("Invalid FPS or inclusive frame range")
    source_rate = Fraction(str(motion.fps))
    duration = Fraction(end - start + 1, 1) / source_rate
    count = math.ceil(duration * fps)
    local_time = np.arange(count, dtype=np.float64) / float(fps)
    coordinates = np.minimum(start + local_time * float(source_rate), end)
    left = np.floor(coordinates).astype(int)
    right = np.minimum(left + 1, end)
    alpha = coordinates - left

    def linear(values):
        return values[left] * (1 - alpha[:, None]) + values[right] * alpha[:, None]

    # Bounded joints interpolate directly (no angle unwrap across joint limits).
    rotations = quaternion_slerp_resample(
        np.arange(start, end + 1, dtype=float), motion.root_rot[start:end + 1], coordinates,
    )
    sampled = replace(
        motion, fps=float(fps), root_pos=linear(motion.root_pos),
        root_rot=rotations, dof_pos=linear(motion.dof_pos), source_frame_indices=None,
    )
    return sampled, coordinates, duration


def camera_target(initial_target, initial_root, root, mode):
    target = np.array(initial_target, dtype=float, copy=True)
    if mode == "follow_xy":
        target[:2] += np.asarray(root)[:2] - np.asarray(initial_root)[:2]
    elif mode != "world_fixed":
        raise ValueError("Unknown camera mode")
    return target


def probe_video(ffprobe: str, path: Path, count: int, fps: Fraction, width: int, height: int):
    result = subprocess.run([
        ffprobe, "-v", "error", "-count_frames", "-show_streams", "-show_format",
        "-of", "json", str(path),
    ], check=True, capture_output=True, text=True)
    info = json.loads(result.stdout)
    streams = info["streams"]
    if len(streams) != 1:
        raise ValueError("Expected exactly one video stream without audio")
    stream = streams[0]
    expected = {"codec_name": "h264", "pix_fmt": "yuv420p", "width": width, "height": height}
    if any(stream.get(k) != v for k, v in expected.items()):
        raise ValueError(f"Unexpected encoded stream: {stream}")
    if int(stream["nb_read_frames"]) != count or Fraction(stream["avg_frame_rate"]) != fps:
        raise ValueError("Encoded frame count/FPS differs from planned output")
    tolerance = max(float(Fraction(stream["time_base"])), 1e-6)
    if abs(float(stream["duration"]) - count / float(fps)) > tolerance:
        raise ValueError("Encoded duration differs from planned output")
    return info


def render_video(robot, motion, destination, *, fps, width, height, mode, ffmpeg, ffprobe):
    model = robot.model
    model.vis.global_.offwidth = width
    model.vis.global_.offheight = height
    model.vis.global_.fovy = 42
    robot.apply_motion_frame(motion, 0)
    initial_root = motion.root_pos[0].copy()
    initial_target = robot.data.xpos[robot.root_body_id].copy()
    # A sphere around robot geoms at the first frame gives a conservative framing.
    mask = model.geom_bodyid > 0
    radius = float(np.max(np.linalg.norm(
        robot.data.geom_xpos[mask] - initial_target, axis=1,
    ) + model.geom_rbound[mask]))
    camera = mujoco.MjvCamera()
    camera.type = mujoco.mjtCamera.mjCAMERA_FREE
    camera.distance = max(2.0, 1.25 * radius / math.sin(math.radians(21)))
    # Explicit world angles for this PoC; no assumed Robot-local forward axis.
    camera.azimuth = 135
    camera.elevation = -15
    option = mujoco.MjvOption()
    option.sitegroup[:] = 0
    # G1 has duplicate collision/visual geoms. Prefer its visual group when present.
    if np.any(model.geom_group == 1):
        option.geomgroup[:] = 0
        option.geomgroup[1] = 1
    count = motion.frame_count
    temporary = destination.with_suffix(".partial.mp4")
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
        "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{width}x{height}",
        "-framerate", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264",
        "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(temporary),
    ]
    started = time.monotonic()
    with destination.with_suffix(".encoder.log").open("wb") as log:
        with mujoco.Renderer(model, height=height, width=width) as renderer:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log, stdout=subprocess.DEVNULL)
            try:
                for index in range(count):
                    robot.apply_motion_frame(motion, index)
                    camera.lookat[:] = camera_target(initial_target, initial_root, motion.root_pos[index], mode)
                    renderer.update_scene(robot.data, camera=camera, scene_option=option)
                    # Display-only ground plane: compiled Robot assets remain untouched.
                    scene = renderer.scene
                    if scene.ngeom < scene.maxgeom:
                        mujoco.mjv_initGeom(
                            scene.geoms[scene.ngeom], mujoco.mjtGeom.mjGEOM_PLANE,
                            np.array([200., 200., .01]), np.zeros(3), np.eye(3).ravel(),
                            np.array([.22, .25, .29, 1.], dtype=np.float32),
                        )
                        scene.ngeom += 1
                    rgb = renderer.render()
                    # Synchronous pipe write provides backpressure; no RGB frame queue.
                    process.stdin.write(rgb.tobytes())
                    if index % 30 == 0 or index == count - 1:
                        print(f"{destination.name}: {index + 1}/{count}", flush=True)
                        print("VIDEO_PROGRESS " + json.dumps({
                            "processed": index + 1, "total": count, "phase": "rendering",
                        }), flush=True)
                process.stdin.close()
                if process.wait() != 0:
                    raise RuntimeError(f"FFmpeg failed; inspect {destination.with_suffix('.encoder.log')}")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                if process.stdin and not process.stdin.closed:
                    process.stdin.close()
    print("VIDEO_PROGRESS " + json.dumps({
        "processed": count, "total": count, "phase": "validating",
    }), flush=True)
    info = probe_video(ffprobe, temporary, count, fps, width, height)
    temporary.rename(destination)
    return {
        "file": destination.name, "sha256": sha256_file(destination),
        "bytes": destination.stat().st_size, "width": width, "height": height,
        "camera": {"mode": mode, "azimuth_world_deg": 135, "elevation_deg": -15,
                   "distance_m": camera.distance, "initial_target": initial_target.tolist(),
                   "fovy_deg": 42},
        "render_seconds": time.monotonic() - started, "probe": info,
    }


def export(args):
    source = args.motion.resolve()
    if source.suffix.lower() != ".npz":
        raise ValueError("PoC requires canonical NPZ")
    config_path = args.config.resolve()
    source_hash = sha256_file(source)
    config_hash = sha256_file(config_path)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if config.get("run_status") in {"partial", "failed"}:
        raise ValueError("Cannot export an incomplete result")
    identity = config["robot"]
    ffmpeg, ffprobe = shutil.which(args.ffmpeg), shutil.which(args.ffprobe)
    if not ffmpeg or not ffprobe:
        raise RuntimeError("FFmpeg and ffprobe must be available")
    fps = Fraction(args.fps)
    if getattr(args, "expected_source_sha256", None) not in {None, source_hash}:
        raise ValueError("Source changed after video submission; select the result again")
    if getattr(args, "expected_config_sha256", None) not in {None, config_hash}:
        raise ValueError("Config changed after video submission; select the result again")
    motion = load_viewer_motion(source, minimal=True)
    robot = RobotViewerModel.from_variant(
        identity["variant"], manufacturer_id=identity["manufacturer"], robot_id=identity["model"],
    )
    robot.validate_motion(motion)
    sampled, coordinates, duration = sample_motion(motion, args.start, args.end, fps)
    with np.load(source, allow_pickle=False) as archive:
        stored_time = np.asarray(archive["time_s"], dtype=float)
        source_frames = np.asarray(archive["source_frame_float"], dtype=float)
    expected_time = stored_time[0] + np.arange(motion.frame_count) / motion.fps
    if (stored_time.shape != (motion.frame_count,) or not np.all(np.isfinite(stored_time))
            or not np.allclose(stored_time, expected_time, atol=1e-7, rtol=0)
            or source_frames.shape != stored_time.shape or not np.all(np.isfinite(source_frames))):
        raise ValueError("PoC requires a valid CFR motion timeline and source mapping")
    record = robot.record
    assets = {name: sha256_file(record.robot_directory / name)
              for name in browser_viewer_asset_paths(record)}
    manifest_hash = sha256_file(record.manifest_path)
    job_id = getattr(args, "job_id", None)
    if job_id is not None and not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise ValueError("Invalid job ID")
    job_id = job_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    output = args.output_root.resolve() / job_id
    output.mkdir(parents=True, exist_ok=False)
    staging = output / "incomplete"
    staging.mkdir()
    metadata = {
        "schema_version": "1.0", "status": "running", "job_id": job_id,
        "source": {"path": str(source), "sha256": source_hash,
                   "config": str(config_path), "config_sha256": config_hash},
        "robot": {"variant": record.variant_id, "manifest_sha256": manifest_hash, "assets": assets},
        "timing": {"input_fps": motion.fps, "output_fps": str(fps), "start_frame": args.start,
                   "end_frame_inclusive": args.end, "input_duration_s": float(duration),
                   "output_frames": sampled.frame_count, "output_duration_s": sampled.frame_count / float(fps),
                   "count_rule": "ceil(duration * output_fps)", "last_pose": "hold",
                   "position_joint_interpolation": "linear", "root_rotation_interpolation": "shortest_path_slerp"},
        "mujoco_version": mujoco.__version__,
                    "exporter_sha256": exporter_sha256(),
        "ffmpeg_version": subprocess.check_output([ffmpeg, "-version"], text=True).splitlines()[0],
        "encoder": {"name": "libx264", "crf": 20, "preset": "medium"}, "videos": [],
    }
    try:
        with (staging / "mapping.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["video_frame", "video_time_s", "retarget_frame_float", "retarget_time_s", "meva_source_frame_float"])
            frame_axis = np.arange(motion.frame_count)
            for k, coordinate in enumerate(coordinates):
                writer.writerow([k, k / float(fps), coordinate,
                                 float(np.interp(coordinate, frame_axis, stored_time)),
                                 float(np.interp(coordinate, frame_axis, source_frames))])
        for resolution in args.resolutions:
            width, height = {"720p": (1280, 720), "1080p": (1920, 1080)}[resolution]
            for mode in args.cameras:
                result = render_video(
                    robot, sampled, staging / f"{source.stem}_{resolution}_{mode}.mp4",
                    fps=fps, width=width, height=height, mode=mode, ffmpeg=ffmpeg, ffprobe=ffprobe,
                )
                metadata["videos"].append(result)
        if sha256_file(source) != source_hash or sha256_file(config_path) != config_hash:
            raise RuntimeError("Source or Config changed during export")
        deferred = getattr(args, "defer_publish", False)
        metadata["status"] = "ready" if deferred else "complete"
        (staging / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        if not deferred:
            staging.rename(output / "complete")
    except BaseException as exc:
        metadata.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        (staging / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        raise
    print(f"{'READY' if deferred else 'COMPLETE'}: {output}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("motion", type=Path)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int, required=True, help="Inclusive output-frame index in input motion")
    parser.add_argument("--fps", default="30")
    parser.add_argument("--resolutions", nargs="+", choices=["720p", "1080p"], default=["720p", "1080p"])
    parser.add_argument("--cameras", nargs="+", choices=["follow_xy", "world_fixed"], default=["follow_xy", "world_fixed"])
    parser.add_argument("--output-root", type=Path, default=Path("workspace/media_exports"))
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--job-id")
    parser.add_argument("--defer-publish", action="store_true")
    parser.add_argument("--expected-source-sha256")
    parser.add_argument("--expected-config-sha256")
    export(parser.parse_args())


if __name__ == "__main__":
    main()
