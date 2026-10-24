from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi import HTTPException
import numpy as np

from server.api import retarget_run_api as jobs
from server.api import retarget_video_api as api
from server.content_hash import sha256_file


class VideoApiTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.rdir = self.root / "retarget"
        self.run_id = "2609230001"
        self.main_id = self.run_id + "-01"
        self.post_id = self.main_id + "-P01"
        self.run = self.rdir / self.run_id
        self.main = self.run / self.main_id
        self.post = self.main / self.post_id
        self.post.mkdir(parents=True)
        cfg = {"robot": {"manufacturer": "unitree", "model": "g1", "variant": "g1_29dof"}}
        for directory, name, config_name in [
            (self.run, self.run_id + "_primary", self.run_id + "_primary_config"),
            (self.main, self.main_id + "_main", self.main_id + "_main_config"),
            (self.post, self.post_id, self.post_id + "_config"),
        ]:
            np.savez_compressed(directory / (name + ".npz"), fps=30., root_pos=np.zeros((6, 3)))
            (directory / (config_name + ".json")).write_text(json.dumps(cfg), encoding="utf-8")
        for module in (api, __import__("server.api.retarget_artifact_api", fromlist=["robot_dir"])):
            self.stack.enter_context(patch.object(module, "robot_dir", return_value=self.rdir))
        self.stack.enter_context(patch.object(api, "export_root", return_value=self.root / "videos"))
        self.stack.enter_context(patch.object(jobs, "CLOUD_JOB_ROOT", self.root / "jobs"))
        self.stack.enter_context(patch.dict(api.JOBS, {}, clear=True))
        self.stack.enter_context(patch.dict(api.JOB_CANCEL_EVENTS, {}, clear=True))
        self.stack.enter_context(patch.object(api.shutil, "which", side_effect=lambda value: value))

    def request(self, **changes):
        values = dict(capsule_id="2607010001", robot_variant="g1_29dof", stage="main",
                      run_id=self.run_id, main_id=self.main_id, start_frame=0, end_frame=5,
                      fps="30", request_id="a" * 32)
        values.update(changes)
        return api.VideoRequest(**values)

    def submit(self, **changes):
        with patch.object(api.threading, "Thread") as worker:
            job = api.start_video(self.request(**changes))
            command = worker.call_args.kwargs["args"][1]
        return job, command

    def ready(self, job_id):
        staging = api.export_root() / job_id / "incomplete"
        staging.mkdir(parents=True)
        video = staging / "video.mp4"
        video.write_bytes(b"validated test video")
        (staging / "metadata.json").write_text(json.dumps({
            "status": "ready", "job_id": job_id,
            "videos": [{"file": video.name, "sha256": sha256_file(video)}],
        }), encoding="utf-8")

    def test_sources_resolve_three_stages_without_writing_inputs(self):
        before = {p: p.read_bytes() for p in self.run.rglob("*") if p.is_file()}
        result = api.get_video_sources("2607010001", "g1_29dof")
        self.assertEqual([s["stage"] for s in result["sources"]], ["primary", "main", "post"])
        self.assertEqual([s["frame_count"] for s in result["sources"]], [6, 6, 6])
        self.assertEqual(before, {p: p.read_bytes() for p in self.run.rglob("*") if p.is_file()})

    def test_partial_and_missing_canonical_results_are_not_offered(self):
        path = self.main / f"{self.main_id}_main_config.json"
        cfg = json.loads(path.read_text()); cfg["run_status"] = "partial"
        path.write_text(json.dumps(cfg))
        (self.run / f"{self.run_id}_primary.npz").unlink()
        result = api.get_video_sources("2607010001", "g1_29dof")
        self.assertEqual([s["stage"] for s in result["sources"]], ["post"])

    def test_invalid_range_fps_and_parent_identity_are_rejected(self):
        for changes in ({"end_frame": 6}, {"start_frame": 4, "end_frame": 3},
                        {"fps": "0"}, {"fps": "1/0"}, {"fps": "121"},
                        {"run_id": "../anything"}, {"main_id": "2501010001-01"},
                        {"stage": "post", "post_id": "2501010001-01-P01"}):
            with self.subTest(changes=changes), self.assertRaises(HTTPException):
                api.start_video(self.request(**changes))
        self.assertFalse(api.JOBS)

    def test_missing_ffmpeg_does_not_start_job(self):
        with patch.object(api.shutil, "which", return_value=None), self.assertRaises(HTTPException) as error:
            api.start_video(self.request())
        self.assertEqual(error.exception.status_code, 503)
        self.assertFalse(api.JOBS)

    def test_duplicate_submission_is_idempotent_and_hashes_are_bound(self):
        with patch.object(api.threading, "Thread") as worker:
            first = api.start_video(self.request())
            second = api.start_video(self.request())
            self.assertEqual(first["job_id"], second["job_id"])
            self.assertEqual(worker.call_count, 1)
            command = worker.call_args.kwargs["args"][1]
            self.assertIn("--expected-source-sha256", command)
            self.assertIn("--defer-publish", command)
            with self.assertRaises(HTTPException) as error:
                api.start_video(self.request(end_frame=2))
            self.assertEqual(error.exception.status_code, 409)

    def test_success_publishes_and_persists_download(self):
        job, command = self.submit()
        def run(*args, **kwargs):
            self.assertIsNone(kwargs["timeout_sec"])
            kwargs["line_callback"]('VIDEO_PROGRESS {"processed":6,"total":6,"phase":"validating"}')
            self.ready(job["job_id"])
            return 0, ["ready"]
        with patch.object(api, "run_managed_process", side_effect=run):
            api._run_video_job(job["job_id"], command)
        self.assertEqual(api.JOBS[job["job_id"]]["status"], "done")
        response = api.download_video(job["job_id"])
        self.assertTrue(Path(response.path).is_file())
        self.assertIn("attachment", response.headers["content-disposition"])
        api.JOBS.clear()
        jobs._restore_cloud_jobs()
        self.assertEqual(api.JOBS[job["job_id"]]["status"], "done")
        self.assertTrue(Path(api.download_video(job["job_id"]).path).is_file())

    def test_cancel_between_encode_and_publish_never_exposes_download(self):
        job, command = self.submit()
        def run(*args, **kwargs):
            self.ready(job["job_id"])
            jobs.cancel_retarget_job(job["job_id"])
            return 0, []
        with patch.object(api, "run_managed_process", side_effect=run):
            api._run_video_job(job["job_id"], command)
        self.assertEqual(api.JOBS[job["job_id"]]["status"], "cancelled")
        self.assertFalse((api.export_root() / job["job_id"] / "complete").exists())
        with self.assertRaises(HTTPException):
            api.download_video(job["job_id"])

    def test_cancelled_queue_does_not_launch_process(self):
        job, command = self.submit()
        jobs.cancel_retarget_job(job["job_id"])
        with patch.object(api, "VIDEO_SLOT", threading.Semaphore(0)), patch.object(api, "run_managed_process") as run:
            api._run_video_job(job["job_id"], command)
            run.assert_not_called()

    def test_process_failure_and_restart_are_terminal_failures(self):
        job, command = self.submit()
        with patch.object(api, "run_managed_process", return_value=(1, ["encoder unavailable"])):
            api._run_video_job(job["job_id"], command)
        self.assertEqual(api.JOBS[job["job_id"]]["status"], "failed")
        with self.assertRaises(HTTPException):
            api.download_video(job["job_id"])
        jobs.update_job(job["job_id"], status="running")
        api.JOBS.clear()
        jobs._restore_cloud_jobs()
        self.assertEqual(api.JOBS[job["job_id"]]["error_code"], "cloud_restarted")

    def test_download_rejects_traversal_and_unknown_job(self):
        for key in ("../anything", "b" * 32):
            with self.assertRaises(HTTPException):
                api.download_video(key)
        job, _ = self.submit()
        api.JOBS[job["job_id"]].update(status="done", files=["../../other.mp4"])
        with self.assertRaises(HTTPException):
            api.download_video(job["job_id"])


if __name__ == "__main__":
    unittest.main()
