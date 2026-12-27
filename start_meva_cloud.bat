@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "VIRTUAL_ENV=%~dp0.venv"
set "MEVA_PORT=8000"
set "MEVA_IK_WORKER_PORT=8010"
for %%D in ("%CD%") do if /I "%%~nxD"=="MEVA_Cloud_Dev" (
    set "MEVA_PORT=8001"
    set "MEVA_IK_WORKER_PORT=8011"
)
if not exist "%VIRTUAL_ENV%\Scripts\python.exe" (
    echo Python not found: "%VIRTUAL_ENV%\Scripts\python.exe"
    exit /b 1
)
set "PATH=%VIRTUAL_ENV%\Scripts;%PATH%"
set "MEVA_WORKSPACE_ROOT=%~dp0workspace"
set "MEVA_RETARGET_ASSETS_ROOT=%~dp0server\retarget_assets"
set "MEVA_IK_BACKEND=local_python"
set "MEVA_REMOTE_IK_URL="
set "MEVA_REMOTE_IK_TOKEN="
set "TEMP=%~dp0workspace\runtime\tmp"
set "TMP=%TEMP%"
set "PIP_CACHE_DIR=%~dp0workspace\runtime\pip-cache"
set "npm_config_cache=%~dp0workspace\runtime\npm-cache"
if not exist "%TEMP%" mkdir "%TEMP%"
echo MEVA Cloud: http://127.0.0.1:%MEVA_PORT%
"%VIRTUAL_ENV%\Scripts\python.exe" -m uvicorn server.main:app --host 127.0.0.1 --port %MEVA_PORT% --reload
endlocal
