"""Build an Ubuntu onedir package from a clean project checkout."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from server.content_hash import sha256_file
from server.managed_process import FROZEN_MODULES


ROOT = Path(__file__).resolve().parents[1]
NAME = "MEVA_Cloud"


def check_media_tools(directory):
    tools = [directory / "ffmpeg", directory / "ffprobe"]
    for tool in tools:
        headers = subprocess.check_output(["readelf", "-l", str(tool)], text=True)
        if "INTERP" in headers:
            raise ValueError(f"Use a self-contained static Linux binary for {tool.name}")
        subprocess.run([str(tool), "-version"], stdout=subprocess.DEVNULL, check=True)
    encoders = subprocess.check_output([str(tools[0]), "-hide_banner", "-encoders"], text=True)
    if "libx264" not in encoders:
        raise ValueError("FFmpeg must include the libx264 encoder used by MEVA Cloud")
    return tools


def main():
    parser = argparse.ArgumentParser(description="Build the MEVA Cloud Ubuntu distribution")
    parser.add_argument("--ffmpeg-dir", type=Path, required=True, help="Directory with static ffmpeg and ffprobe")
    parser.add_argument("--pose-model", type=Path, help="Optionally include pose_landmarker_full.task")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("build the Ubuntu bundle on Linux")
    output = args.output_dir.resolve()
    bundle = output / NAME
    if bundle.exists():
        parser.error(f"{bundle} already exists; choose a fresh --output-dir")
    tools = check_media_tools(args.ffmpeg_dir.resolve())

    with TemporaryDirectory(prefix="meva-pyinstaller-") as temporary:
        staging = Path(temporary)
        exporter_hash = staging / "video_export.sha256"
        exporter_hash.write_text(sha256_file(ROOT / "server/retarget/video_export.py") + "\n", encoding="ascii")
        command = [
            sys.executable, "-m", "PyInstaller", "--onedir", "--contents-directory", ".",
            "--name", NAME, "--paths", str(ROOT),
            "--distpath", str(output), "--specpath", str(staging), "--workpath", str(staging / "build"),
            "--collect-submodules", "uvicorn", "--collect-submodules", "av",
            "--collect-binaries", "mediapipe", "--collect-data", "mediapipe",
            "--add-data", "app:app", "--add-data", "server/robots:server/robots",
            "--add-data", "server/retarget_assets:server/retarget_assets",
            "--add-data", f"{exporter_hash}:server/retarget",
        ]
        for module in FROZEN_MODULES:
            command.extend(("--hidden-import", module))
        command.append(str(ROOT / "scripts/launch_distribution.py"))
        subprocess.run(command, cwd=ROOT, check=True)

    media_tools = bundle / "media-tools"
    media_tools.mkdir()
    for tool in tools:
        shutil.copy2(tool, media_tools / tool.name)
    if args.pose_model:
        shutil.copy2(args.pose_model, media_tools / "pose_landmarker_full.task")
    executable = bundle / NAME
    subprocess.run([str(executable), "--check"], check=True)
    for module in FROZEN_MODULES:
        subprocess.run([str(executable), "--run-module", module, "--help"], check=True)
    print(f"Bundle ready for Ubuntu integration testing: {bundle}")


if __name__ == "__main__":
    main()
