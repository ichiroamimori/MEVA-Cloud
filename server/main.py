from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from server.api.capsule_api import router as capsule_router
from server.api.capsule_delivery_api import router as capsule_delivery_router
from server.api.retarget_api import router as retarget_router
from server.api.service_context_api import router as service_context_router


from server.api.multimodal_api import router as multimodal_router

from server.api.source_upload_api import router as source_upload_router

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"

app = FastAPI(title="MEVA Cloud Local")

# Register API first; the static "/" mount must come last.
app.include_router(source_upload_router)
app.include_router(multimodal_router)
app.include_router(capsule_router)
app.include_router(capsule_delivery_router)
app.include_router(retarget_router)
app.include_router(service_context_router)

app.mount(
    "/",
    StaticFiles(directory=str(APP_DIR), html=True),
    name="app",
)
