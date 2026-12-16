# Independent development environment

- Stable application: `C:/works/MEVA_Cloud`, port 8000. It was not modified.
- Development application: `C:/works/MEVA_Cloud_Dev`, port 8001.
- Start with `start_meva_cloud_dev.bat` (or `start_meva_cloud.bat`).
- Code, workspace data and installed Python packages are independent file copies; no links to the stable project are used.
- `.git` was excluded when this directory was copied. Development is now tracked
  on the `dev` branch of `https://github.com/ichiroamimori/MEVA-Cloud.git`,
  retaining the stable application's Git history. Runtime workspace data,
  local migration backups, dependencies and environment secrets are excluded.
- Transient runtime, IK transfer/worker jobs and upload sessions were excluded.
- Python venv was recreated and packages copied from the existing environment without modifying it. The base Python 3.13 installation is shared, not the site-packages.
- The launcher overrides workspace/assets/temp/cache paths and uses local IK. Remote IK must be configured separately for development.
- Existing exported-media JSON absolute paths were relocated in the development copy.
- NEON integration is not implemented; this is an isolated baseline copy.
- Use this launcher to obtain the isolation settings; arbitrary manual launches may inherit different environment variables.

## Development-only cleanup
Removed root deletion_candidates/ and legacy website assets/. Current app/assets/ and the design folder are retained. Root legacy index.html remains as reference and is not served by server.main; its old assets are no longer available in this copy.

## Application version

Set `APP_VERSION` in `server/service_context.py` to update the version shown
in the user menu under About.

## Ubuntu desktop distribution

Build the PyInstaller one-folder bundle on the oldest Ubuntu version you
intend to support, using the same CPU architecture as the target PCs. The
build PC needs Python 3.13 and installation tools. The target runs the
bundled interpreter, FFmpeg and FFprobe.

On the build PC, install Git and GNU binutils, then run from the project root
with Python 3.13 available through uv:

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r server/requirements.txt 'PyInstaller==6.22.3'
.venv/bin/python -m scripts.build_ubuntu --ffmpeg-dir /path/to/static-ffmpeg
tar -C dist -czf dist/MEVA_Cloud_Ubuntu.tar.gz MEVA_Cloud
```

Use known-source static Linux FFmpeg and FFprobe executables from the same
build. FFmpeg must include libx264. Before redistribution include the
applicable FFmpeg and x264 notices and arrange access to the corresponding
source. Add `--pose-model /path/to/pose_landmarker_full.task` to the build
command if external-camera synchronization must work without a model
download. The app, browser assets, and robot assets are packaged together.
The application backend is bundled as Python bytecode. Browser assets remain
readable.

Extract the tarball on the Ubuntu PC and run `./MEVA_Cloud/MEVA_Cloud` as a
regular user. Open <http://127.0.0.1:8001/>. The executable creates a sibling
`workspace/`; this is where existing Capsule data can be copied separately if
needed. The build does not bundle existing workspace data. Native MuJoCo
VIEWER and render-to-video require a working graphical/OpenGL environment.

The build checks application imports, robot catalog, the bundled media
executables and the entry points for Primary, Main, Post, video export and
the native viewer. Verify an actual synchronization and retarget/export on
the destination Ubuntu version before distributing.
