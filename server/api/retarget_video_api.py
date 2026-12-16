"""Video export on the existing persisted Retarget job store/process lifecycle."""
from __future__ import annotations

from fractions import Fraction
import json
import math
import os
from pathlib import Path
import shutil
import threading
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from server.api.retarget_artifact_api import (
    JOBS, JOBS_LOCK, RUN_RE, atomic_write_json, list_main_result_ids, list_run_ids,
    resolve_main_result_dir, resolve_post_result_dir, robot_dir, run_config_path,
)
from server.api.retarget_run_api import (
    JOB_CANCEL_EVENTS, JOB_ID_RE, _list_post_ids, _persist_job_unlocked, _register_job,
    _utc_now, update_job,
)
from server.api.retarget_robot_api import repo_root
from server.content_hash import sha256_file
from server.managed_process import ManagedProcessCancelled, python_module_command, run_managed_process
from server.retarget_config_store import workspace_root


router = APIRouter()
VIDEO_SLOT = threading.Semaphore(1)
SUBMIT_LOCK = threading.Lock()
ACTIVE = {"queued", "running", "cancelling"}


class VideoSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capsule_id: str
    robot_variant: str
    user_id: str = "local_user"
    stage: Literal["primary", "main", "post"]
    run_id: str
    main_id: str = "legacy"
    post_id: str = "new"


class VideoRequest(VideoSource):
    start_frame: int = Field(ge=0, strict=True)
    end_frame: int = Field(ge=0, strict=True)
    fps: str = Field(default="30", max_length=24)
    resolution: Literal["720p", "1080p"] = "1080p"
    camera: Literal["follow_xy", "world_fixed"] = "follow_xy"
    request_id: str = Field(pattern=r"^[0-9a-f]{32}$")


def export_root() -> Path:
    return workspace_root() / "media_exports"


def resolve_source(selection: VideoSource):
    if not RUN_RE.fullmatch(selection.run_id):
        raise HTTPException(400, "Select a completed Primary result")
    root = robot_dir(selection.capsule_id, selection.robot_variant, selection.user_id).resolve()
    run = root / selection.run_id
    if selection.stage == "primary":
        result_id = selection.run_id
        motion = run / f"{result_id}_primary.npz"
        config = run_config_path(selection.capsule_id, selection.robot_variant, result_id, selection.user_id)
    elif selection.stage == "main":
        result_id = selection.run_id if selection.main_id == "legacy" else selection.main_id
        directory = run if selection.main_id == "legacy" else resolve_main_result_dir(
            selection.capsule_id, selection.robot_variant, selection.run_id, selection.main_id, selection.user_id,
        )
        motion = directory / f"{result_id}_main.npz"
        candidates = [directory / f"{result_id}_main_config.json", directory / "main.json",
                      directory / f"{result_id}_main.json"]
        config = next((p for p in candidates if p.is_file()), candidates[0])
    else:
        result_id = selection.post_id
        directory = resolve_post_result_dir(
            selection.capsule_id, selection.robot_variant, selection.run_id,
            selection.main_id, selection.post_id, selection.user_id,
        )
        motion = directory / f"{result_id}.npz"
        config = directory / f"{result_id}_config.json"
    for path in (motion, config):
        if not path.resolve().is_relative_to(root) or not path.is_file():
            raise HTTPException(404, "Completed motion NPZ and Config snapshot are required")
    try:
        cfg = json.loads(config.read_text(encoding="utf-8"))
        if cfg.get("run_status") in {"partial", "failed"}:
            raise ValueError("Incomplete result")
        if cfg["robot"]["variant"] != selection.robot_variant:
            raise ValueError("Robot does not match result")
        with np.load(motion, allow_pickle=False) as archive:
            fps = float(archive["fps"])
            shape = archive["root_pos"].shape
            if len(shape) != 2 or shape[1] != 3 or not shape[0] or not math.isfinite(fps) or fps <= 0:
                raise ValueError("Invalid motion timeline")
        return motion, config, {"result_id": result_id, "frame_count": shape[0], "input_fps": fps}
    except (KeyError, ValueError, TypeError, OSError) as exc:
        raise HTTPException(400, f"Result is unavailable for video: {exc}") from exc


@router.get("/video/sources")
def get_video_sources(capsule_id: str, robot_variant: str, user_id: str = "local_user"):
    root = robot_dir(capsule_id, robot_variant, user_id)
    sources = []
    unavailable = 0

    def add(stage, run_id, main_id="legacy", post_id="new"):
        nonlocal unavailable
        selection = VideoSource(capsule_id=capsule_id, robot_variant=robot_variant, user_id=user_id,
                                stage=stage, run_id=run_id, main_id=main_id, post_id=post_id)
        try:
            _, _, info = resolve_source(selection)
            sources.append({**selection.model_dump(), **info})
        except HTTPException:
            unavailable += 1

    for run_id in list_run_ids(root):
        add("primary", run_id)
        run = root / run_id
        if (run / f"{run_id}_main.npz").is_file():
            add("main", run_id)
        for main_id in list_main_result_ids(run, run_id):
            add("main", run_id, main_id)
            main = resolve_main_result_dir(capsule_id, robot_variant, run_id, main_id, user_id)
            for post_id in _list_post_ids(main, main_id):
                add("post", run_id, main_id, post_id)
    return {"sources": sources, "unavailable_count": unavailable}


def _run_video_job(job_id: str, command: list[str]) -> None:
    cancel = JOB_CANCEL_EVENTS[job_id]
    acquired = False
    try:
        while not acquired:
            if cancel.is_set():
                raise ManagedProcessCancelled()
            acquired = VIDEO_SLOT.acquire(timeout=.2)
        if cancel.is_set():
            raise ManagedProcessCancelled()
        update_job(job_id, status="running", phase="preparing", message="動画を準備しています", started_at=_utc_now())

        def progress(line):
            if not line.startswith("VIDEO_PROGRESS "):
                return
            info = json.loads(line.removeprefix("VIDEO_PROGRESS "))
            done, total = int(info["processed"]), int(info["total"])
            update_job(job_id, processed=done, total=total, phase=info["phase"],
                       progress=min(.99, done / max(1, total)),
                       message="動画を検証しています" if info["phase"] == "validating" else f"{done} / {total} frames")

        code, logs = run_managed_process(command, cwd=repo_root(), cancel_event=cancel,
                                         timeout_sec=None, line_callback=progress, log_limit=500)
        folder = export_root() / job_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "worker.log").write_text("\n".join(logs), encoding="utf-8")
        if code != 0:
            raise RuntimeError("\n".join(logs[-15:]) or "動画生成に失敗しました")
        staging = folder / "incomplete"
        metadata = json.loads((staging / "metadata.json").read_text(encoding="utf-8"))
        if metadata.get("status") != "ready" or metadata.get("job_id") != job_id or len(metadata.get("videos", [])) != 1:
            raise ValueError("Invalid video artifact manifest")
        name = metadata["videos"][0]["file"]
        if Path(name).name != name or not name.endswith(".mp4"):
            raise ValueError("Invalid video artifact name")
        if sha256_file(staging / name) != metadata["videos"][0]["sha256"]:
            raise ValueError("Video artifact hash mismatch")
        # Serialize publication against the existing Cancel endpoint.
        with JOBS_LOCK:
            if cancel.is_set():
                raise ManagedProcessCancelled()
            metadata["status"] = "complete"
            atomic_write_json(staging / "metadata.json", metadata)
            staging.rename(folder / "complete")
            JOBS[job_id].update(status="done", phase="complete", progress=1., files=[name],
                                message="動画が完成しました", finished_at=_utc_now(),
                                download_url=f"/api/retarget/video/jobs/{job_id}/download")
            _persist_job_unlocked(job_id)
    except ManagedProcessCancelled:
        update_job(job_id, status="cancelled", phase="cancelled", message="動画生成を中止しました", finished_at=_utc_now())
    except Exception as exc:
        update_job(job_id, status="failed", phase="failed", message="動画生成に失敗しました",
                   error=f"{type(exc).__name__}: {exc}", finished_at=_utc_now())
    finally:
        if acquired:
            VIDEO_SLOT.release()


@router.post("/video/jobs")
def start_video(req: VideoRequest):
    with SUBMIT_LOCK:
        request = req.model_dump()
        with JOBS_LOCK:
            previous = JOBS.get(req.request_id)
            if previous:
                if previous.get("operation") != "render_motion_video" or previous.get("request") != request:
                    raise HTTPException(409, "Request ID already used for different settings")
                return dict(previous)
            if sum(j.get("operation") == "render_motion_video" and j.get("status") in ACTIVE for j in JOBS.values()) >= 8:
                raise HTTPException(429, "動画生成の待機件数が多いため、完了後に再実行してください")
        motion, config, info = resolve_source(req)
        if not 0 <= req.start_frame <= req.end_frame < info["frame_count"]:
            raise HTTPException(400, "Start/End must be within the selected result (inclusive, zero-based)")
        try:
            fps = Fraction(req.fps)
            if not 1 <= fps <= 120:
                raise ValueError()
        except (ValueError, ZeroDivisionError):
            raise HTTPException(400, "FPS must be between 1 and 120 (e.g. 30 or 30000/1001)") from None
        ffmpeg = shutil.which(os.environ.get("MEVA_FFMPEG_PATH", "ffmpeg"))
        ffprobe = shutil.which(os.environ.get("MEVA_FFPROBE_PATH", "ffprobe"))
        if not ffmpeg or not ffprobe:
            raise HTTPException(503, "動画生成サーバーでFFmpeg / ffprobeが見つかりません")
        count = math.ceil(Fraction(req.end_frame - req.start_frame + 1, 1) / Fraction(str(info["input_fps"])) * fps)
        command = [*python_module_command("server.retarget.video_export", str(motion), flags=("-B",)),
                   "--config", str(config), "--start", str(req.start_frame), "--end", str(req.end_frame),
                   "--fps", str(fps), "--resolutions", req.resolution, "--cameras", req.camera,
                   "--output-root", str(export_root()), "--job-id", req.request_id, "--defer-publish",
                   "--expected-source-sha256", sha256_file(motion), "--expected-config-sha256", sha256_file(config),
                   "--ffmpeg", ffmpeg, "--ffprobe", ffprobe]
        job = {"job_id": req.request_id, "operation": "render_motion_video", "request": request,
               "status": "queued", "phase": "queued", "progress": 0., "processed": 0, "total": count,
               "message": "動画生成の順番を待っています", "created_at": _utc_now(), "files": []}
        _register_job(req.request_id, job)
        try:
            threading.Thread(target=_run_video_job, args=(req.request_id, command), daemon=True,
                             name=f"video-{req.request_id}").start()
        except Exception as exc:
            update_job(req.request_id, status="failed", message="動画生成を開始できませんでした", error=str(exc), finished_at=_utc_now())
            raise HTTPException(500, "Could not start video worker") from exc
        with JOBS_LOCK:
            return dict(JOBS[req.request_id])


@router.get("/video/jobs/{job_id}/download")
def download_video(job_id: str):
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(404, "Video not found")
    with JOBS_LOCK:
        job = dict(JOBS.get(job_id, {}))
    if job.get("operation") != "render_motion_video" or job.get("status") != "done":
        raise HTTPException(404, "Completed video not found")
    files = job.get("files", [])
    if len(files) != 1 or Path(files[0]).name != files[0] or not files[0].endswith(".mp4"):
        raise HTTPException(404, "Video not found")
    path = export_root() / job_id / "complete" / files[0]
    if not path.resolve().is_relative_to(export_root().resolve()) or not path.is_file():
        raise HTTPException(404, "Video not found")
    return FileResponse(path, media_type="video/mp4", filename=path.name)
