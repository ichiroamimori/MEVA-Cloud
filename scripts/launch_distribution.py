"""Entry point for the desktop distribution and its existing CLI subprocesses."""

import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys

from server.managed_process import FROZEN_MODULES


def main():
    if sys.argv[1:2] == ["--run-module"]:
        if len(sys.argv) < 3 or sys.argv[2] not in FROZEN_MODULES:
            raise SystemExit("Unknown MEVA Cloud command")
        module = sys.argv[2]
        sys.argv = sys.argv[2:]
        sys.stdout.reconfigure(line_buffering=True)
        runpy.run_module(module, run_name="__main__", alter_sys=True)
        return

    parser = argparse.ArgumentParser(description="Start MEVA Cloud")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--check", action="store_true", help="Check application and FFmpeg startup")
    args = parser.parse_args()
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
        os.chdir(root)
        (root / "workspace").mkdir(exist_ok=True)
        for tool in ("ffmpeg", "ffprobe"):
            os.environ.setdefault(f"MEVA_{tool.upper()}_PATH", str(root / "media-tools" / tool))
        pose_model = root / "media-tools" / "pose_landmarker_full.task"
        if pose_model.is_file():
            os.environ.setdefault("MEVA_POSE_MODEL_PATH", str(pose_model))

    import uvicorn
    from server.main import app

    if args.check:
        from server.multimodal.video import executable
        from server.robot_registry import public_catalog

        public_catalog()
        for tool in ("ffmpeg", "ffprobe"):
            subprocess.run([executable(tool), "-version"], stdout=subprocess.DEVNULL, check=True)
        print("MEVA Cloud assets, FFmpeg and FFprobe are ready")
        return

    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
