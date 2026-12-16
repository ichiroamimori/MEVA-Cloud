"""Capsule quick retarget and downloadable multimodal results."""
import json
import math
import tempfile
import threading
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
import numpy as np
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from server.api.capsule_api import INVALID_FILENAME_RE, RESERVED_FILENAMES
from server.api.retarget_artifact_api import JOBS, JOBS_LOCK, run_config_path
from server.api.retarget_config_api import (
    _capsule_runtime_context, _overlay_main_defaults, get_shared_config,
)
from server.api.retarget_robot_api import _registered_variant, _validate_retarget_config_or_http
from server.api.retarget_run_api import (
    JOB_CANCEL_EVENTS, MainRunRequest, RunRequest, _register_job, _utc_now,
    cancel_retarget_job, get_retarget_job, run_main_start, run_retarget_start, update_job,
)
from server.api.retarget_video_api import VideoSource, get_video_sources, resolve_source
from server.capsule_data import bind_target_robot, effective_meva, inventory, manifest, require_target_robot, synchronized, target_robot
from server.multimodal.storage import capsule_path, read, within
from server.retarget_config_store import ConfigStoreError, load_config
from server.robot_registry import public_catalog
from server.source_streams import csv_info


router = APIRouter(prefix="/api/capsule-delivery", tags=["capsule-delivery"])
submit_lock = threading.Lock()
active_states = {"queued", "running", "cancelling"}


class QuickRequest(BaseModel):
    robot_variant: str
    calculation_fps: int = Field(strict=True, ge=1)
    request_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    backend: Literal["local_python", "remote_python"] | None = None


def get_capsule(capsule_id):
    try:
        return capsule_path(capsule_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


def wait_for_stage(job_id, stage, submitted):
    child_id = submitted["job_id"]
    cancelled = JOB_CANCEL_EVENTS[job_id]
    update_job(job_id, phase=stage, child_job_id=child_id)
    previous = None
    sent_cancel = False
    while True:
        if cancelled.is_set() and not sent_cancel:
            cancel_retarget_job(child_id)
            sent_cancel = True
        child = get_retarget_job(child_id)
        if child["status"] not in active_states:
            if cancelled.is_set() or child["status"] == "cancelled":
                return None
            if child["status"] != "done":
                raise RuntimeError(child.get("error") or child.get("message") or f"{stage} failed")
            return child
        progress = child.get("progress", 0)
        message = f"{stage.title()} · {child.get('message') or child['status']}"
        snapshot = (progress, message)
        if snapshot != previous and not cancelled.is_set():
            update_job(job_id, progress=(progress + (stage == "main")) / 2, message=message)
            previous = snapshot
        # A short polling period lets a cancellation reach the active child stage.
        if cancelled.is_set():
            threading.Event().wait(0.1)
        else:
            cancelled.wait(0.2)


def run_quick(job_id, cap, req, primary, main_standard, variant):
    cancelled = JOB_CANCEL_EVENTS[job_id]
    try:
        if not cancelled.is_set():
            update_job(job_id, status="running", started_at=_utc_now(), message="Starting Primary")
            primary_job = wait_for_stage(job_id, "primary", run_retarget_start(RunRequest(
                capsule_id=cap.name, robot_variant=req.robot_variant,
                calculation_fps=req.calculation_fps, config=primary, backend=req.backend,
            )))
            if primary_job and not cancelled.is_set():
                run_id = primary_job["run_id"]
                update_job(job_id, run_id=run_id)
                primary_saved = read(run_config_path(cap.name, req.robot_variant, run_id))
                main_config = _overlay_main_defaults(primary_saved, main_standard)
                main_config["retarget_stage"] = "main"
                _validate_retarget_config_or_http(variant, main_config)
                main_job = wait_for_stage(job_id, "main", run_main_start(MainRunRequest(
                    capsule_id=cap.name, robot_variant=req.robot_variant, run_id=run_id,
                    config=main_config, backend=primary_job["backend"],
                )))
                if main_job and not cancelled.is_set():
                    update_job(job_id, status="done", phase="complete", progress=1,
                               main_id=main_job["main_id"], message="Main completed", finished_at=_utc_now())
                    return
        update_job(job_id, status="cancelled", message="Cancelled", finished_at=_utc_now())
    except Exception as exc:
        error = exc.detail if isinstance(exc, HTTPException) else str(exc)
        update_job(job_id, status="cancelled" if cancelled.is_set() else "failed",
                   message=str(error), error=str(error), finished_at=_utc_now())


def quick_timeline(cap, context):
    if context["synchronized"]:
        return context["timeline"]
    if not context["legacy_meva"]:
        return None
    source_cap, source = effective_meva(cap)
    path = within(source_cap, source["file"].replace("\\", "/"))
    stat = path.stat()
    fps = float(source.get("sampling_rate_hz") or 100)
    frames = csv_info(str(path), stat.st_size, stat.st_mtime_ns, fps, True)["frame_count"]
    if frames <= 0:
        raise ValueError("MEVA CSV has no motion frames")
    return {"frame_count": frames, "sampling_rate_hz": fps}


@router.post("/{capsule_id}/retarget")
def start_quick(capsule_id: str, req: QuickRequest):
    cap = get_capsule(capsule_id)
    variant = _registered_variant(req.robot_variant)
    with submit_lock:
        with JOBS_LOCK:
            previous = JOBS.get(req.request_id)
            if previous:
                if previous.get("stage") != "quick" or previous.get("capsule_id") != capsule_id or previous.get("request") != req.model_dump():
                    raise HTTPException(409, "Request ID already in use")
                return dict(previous)
            if any(job.get("stage") == "quick" and job.get("capsule_id") == capsule_id
                   and job["status"] in active_states for job in JOBS.values()):
                raise HTTPException(409, "A quick retarget is already running for this Capsule")
        try:
            timeline = quick_timeline(cap, inventory(cap))
        except (ValueError, OSError) as exc:
            raise HTTPException(409, f"Cannot read MEVA source: {exc}") from exc
        if not timeline:
            raise HTTPException(409, "Add MEVA data or synchronize the Capsule first")
        try:
            require_target_robot(cap, req.robot_variant)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        settings = _capsule_runtime_context(capsule_id, req.robot_variant)
        source_fps = settings["source"]["sampling_rate_hz"]
        frame_count = timeline["frame_count"]
        if req.calculation_fps * frame_count > 2_147_483_647 * source_fps:
            raise HTTPException(400, "Calculation frame count exceeds the supported frame index range")
        try:
            primary = get_shared_config(
                capsule_id, "xenoma", "primary_standard.json",
                manufacturer=variant.manufacturer_id, robot_variant=req.robot_variant,
            )["config"]
            primary["frame_range"] = {"start": 0, "stop": frame_count, "step": 1}
            _, main_standard = load_config(
                scope="xenoma", filename="main_standard.json", source_type="meva",
                manufacturer=variant.manufacturer_id, robot_variant=req.robot_variant, stage="main",
            )
        except (HTTPException, ConfigStoreError) as exc:
            if isinstance(exc, HTTPException) and exc.status_code != 404:
                raise
            raise HTTPException(409, "Primary and Main standard configurations are required for this robot") from exc
        try:
            bind_target_robot(cap, variant)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        job = dict(job_id=req.request_id, stage="quick", phase="primary", status="queued", progress=0,
                   capsule_id=capsule_id, request=req.model_dump(), message="Starting Primary", submitted_at=_utc_now())
        _register_job(req.request_id, job)
        try:
            threading.Thread(target=run_quick, args=(req.request_id, cap, req, primary, main_standard, variant), daemon=True).start()
        except RuntimeError as exc:
            update_job(req.request_id, status="failed", message=str(exc), finished_at=_utc_now())
            raise HTTPException(503, "Could not start quick retarget") from exc
        return get_retarget_job(req.request_id)


def completed_motion(selection):
    motion, config, info = resolve_source(selection)
    package = motion.with_suffix(".pkl")
    if not package.resolve().is_relative_to(motion.parent.resolve()) or not package.is_file():
        raise HTTPException(404, "Completed motion PKL is required")
    return motion, package, read(config), info


def completed_results(capsule_id, variant, user_id="local_user"):
    completed = set()
    for item in get_video_sources(capsule_id, variant, user_id)["sources"]:
        if item["stage"] == "primary":
            continue
        parent = (item["run_id"], item["main_id"])
        try:
            selection = VideoSource.model_validate({k: item[k] for k in VideoSource.model_fields})
            _, _, cfg, _ = completed_motion(selection)
        except HTTPException:
            continue
        if item["stage"] == "main":
            completed.add(parent)
        elif parent not in completed:
            continue
        yield {**item, "note": cfg.get("note", "") if item["stage"] == "main" else ""}


def legacy_delivery_results(cap):
    """Return a robot only when all completed results identify one variant."""
    results = []
    candidates = []
    if (cap / "retarget").is_dir():
        for robot in public_catalog()["robots"]:
            if not robot["enabled"]:
                continue
            for variant in robot["variants"]:
                key = variant["id"]
                if not variant["enabled"] or not (cap / "retarget" / key).is_dir():
                    continue
                rows = list(completed_results(cap.name, key, cap.parent.parent.name))
                if rows:
                    candidates.append({
                        "manufacturer": robot["manufacturer_id"], "model": robot["robot_id"],
                        "variant": key, "name": robot["robot_name"], "variant_name": variant["short_name"],
                    })
                    results.extend(rows)
    return (candidates[0] if len(candidates) == 1 else None), results


def export_prefix(capsule_id, title):
    name = INVALID_FILENAME_RE.sub("_", title or "").strip().rstrip(". ")
    if name.split(".", 1)[0].upper() in RESERVED_FILENAMES:
        name = "_" + name
    # Leave room for the ID and the longest data suffix under the filename limit.
    budget = 255 - len(f"{capsule_id}__RightWristPosition.csv".encode("utf-8"))
    name = name.encode("utf-8")[:budget].decode("utf-8", errors="ignore").rstrip(". ")
    return f"{capsule_id}_{name}" if name else capsule_id


def capsule_assets(cap, data, prefix):
    files = data.get("files", {})
    definitions = [
        ("egovision", files.get("video"), "EgoView.mp4", None),
        ("wrist_view_right", files.get("wrist_view_right"), "RightWristView.mp4", None),
        ("wrist_view_left", files.get("wrist_view_left"), "LeftWristView.mp4", None),
    ]
    for index, video in enumerate(data.get("external_videos", []), 1):
        if video.get("synchronized"):
            number = video["index"] + 1 if video.get("index") is not None else index
            definitions.append(("external_camera", video.get("file"), f"ExternalView{number}.mp4", number))
    definitions.extend([
        ("gaze", files.get("gaze"), "Gaze.csv", None),
        ("wrist_position_right", files.get("wrist_position_right"), "RightWristPosition.csv", None),
        ("wrist_position_left", files.get("wrist_position_left"), "LeftWristPosition.csv", None),
        ("tactile", files.get("tactile"), "Tactile.csv", None),
    ])
    assets = []
    for kind, name, output, number in definitions:
        if name:
            source = within(cap, data.get("asset_locations", {}).get(name, "capsule/" + name))
            source.relative_to((cap / "capsule").resolve())
            if not source.is_file():
                continue
            assets.append((kind, source, f"{prefix}_{output}", number))
    return assets


@router.get("/{capsule_id}")
def delivery_context(capsule_id: str):
    cap = get_capsule(capsule_id)
    context = inventory(cap)
    try:
        context["retarget_timeline"] = quick_timeline(cap, context)
    except (ValueError, OSError) as exc:
        context["retarget_timeline"] = None
        context["retarget_error"] = f"Cannot read MEVA source: {exc}"
    prefix = export_prefix(cap.name, read(cap / "metadata.json").get("title"))
    context.update(zip_name=f"{prefix}.zip", motion_name=f"{prefix}_RobotMotion.pkl",
                   metadata_name=f"{prefix}_Metadata.json")
    fixed = context["target_robot"]
    with JOBS_LOCK:
        jobs = [dict(job) for job in JOBS.values() if job.get("stage") == "quick" and job.get("capsule_id") == capsule_id]
    context["quick_job"] = max(jobs, key=lambda job: job["submitted_at"], default=None)
    data = manifest(cap) if context["synchronized"] else {}
    try:
        context["assets"] = [{"type": kind, "name": name, "number": number}
                             for kind, _, name, number in capsule_assets(cap, data, prefix)]
    except (ValueError, OSError) as exc:
        context["assets"] = []
        context["asset_error"] = str(exc)
    if fixed:
        context["results"] = list(completed_results(capsule_id, fixed["variant"]))
    else:
        context["target_robot"], context["results"] = legacy_delivery_results(cap)
    return context


def motion_start(motion, config, cap, data):
    with np.load(motion, allow_pickle=False) as values:
        key = next((key for key in ("source_frame_float", "source_frame_nearest", "source_frame_indices") if key in values), None)
        if key is None:
            raise ValueError("Result has no source-frame mapping")
        first = float(values[key][0])
    timeline = data.get("timeline")
    if not timeline:
        return 0.0
    if config.get("source", {}).get("capsule_grid"):
        source_path = config["source"].get("original_file", "")
        if Path(source_path).name != data["files"].get("meva"):
            raise ValueError("Result belongs to a different synchronized timeline")
        return first / float(timeline["sampling_rate_hz"])
    display = data["files"]["display"]
    mapping = read(within(cap, data["asset_locations"][display]))["meva_source_frame"]
    original_rate = float(read(cap / "metadata.json")["meva_source"]["sampling_rate_hz"])
    return (first - float(mapping[0])) / original_rate


@router.get("/{capsule_id}/zip")
def download_zip(capsule_id: str, stage: Literal["main", "post"], run_id: str,
                 main_id: str = "legacy", post_id: str = "new"):
    cap = get_capsule(capsule_id)
    fixed = target_robot(cap)
    if not fixed:
        raise HTTPException(409, "Export requires a fixed Target Robot or completed results for a single robot variant")
    if not synchronized(cap) and not inventory(cap)["legacy_meva"]:
        raise HTTPException(409, "Generate synchronized Capsule data first")
    selection = VideoSource(capsule_id=capsule_id, robot_variant=fixed["variant"], stage=stage,
                            run_id=run_id, main_id=main_id, post_id=post_id)
    motion, pkl, config, info = completed_motion(selection)
    if stage == "post":
        completed_motion(selection.model_copy(update={"stage": "main", "post_id": "new"}))
    data = manifest(cap) if synchronized(cap) else {}
    title = read(cap / "metadata.json").get("title")
    prefix = export_prefix(cap.name, title)
    motion_name = f"{prefix}_RobotMotion.pkl"
    metadata_name = f"{prefix}_Metadata.json"
    archive = tempfile.TemporaryFile()
    try:
        assets = capsule_assets(cap, data, prefix)
        start = motion_start(motion, config, cap, data)
        if not math.isfinite(start):
            raise ValueError("Invalid motion start time")
        timeline = data.get("timeline")
        reference = data.get("time_reference") or (timeline or {}).get("time_reference")
        if reference is None and (timeline or {}).get("start_utc_ns") is not None:
            reference = "UTC"
        metadata = {
            "schema_version": 1, "capsule_id": capsule_id, "title": title,
            "target_robot": fixed, "timeline": timeline, "time_reference": reference,
            "result": {"stage": stage, "run_id": run_id, "main_id": main_id, **info,
                       "start_seconds": start},
            "files": [{"type": "robot_motion", "path": motion_name, "fps": info["input_fps"],
                       "frame_count": info["frame_count"], "start_seconds": start},
                      *[{"type": kind, "path": name, "fps": timeline["sampling_rate_hz"],
                         "frame_count": timeline["frame_count"], "start_seconds": 0}
                        for kind, _, name, _ in assets]],
        }
        with ZipFile(archive, "w", allowZip64=True) as bundle:
            bundle.write(pkl, motion_name, compress_type=ZIP_DEFLATED)
            for _, source, name, _ in assets:
                bundle.write(source, name, compress_type=ZIP_DEFLATED if name.endswith(".csv") else ZIP_STORED)
            bundle.writestr(metadata_name, json.dumps(metadata, ensure_ascii=False, indent=2, allow_nan=False), compress_type=ZIP_DEFLATED)
        length = archive.tell()
        archive.seek(0)
    except (OSError, TypeError, KeyError, ValueError, IndexError) as exc:
        archive.close()
        raise HTTPException(409, f"Cannot prepare export: {exc}") from exc
    name = f"{prefix}.zip"
    fallback = name if name.isascii() and name.isprintable() else f"{cap.name}.zip"
    return StreamingResponse(iter(lambda: archive.read(1024 * 1024), b""), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(name, safe="")}',
                                      "Content-Length": str(length)},
                             background=BackgroundTask(archive.close))
