"""Read-only local preview of the generated G1 package (port 8012)."""
import json
import sys
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from server.robot_model_import import record_for
from server.robot_browser_viewer import browser_viewer_config, resolve_browser_asset
from preview_meva import router as meva_router

PACKAGE = Path(__file__).parent / 'generated' / 'g1_model_only'
app = FastAPI(docs_url=None, redoc_url=None)
app.include_router(meva_router)


def candidate():
    record = record_for(PACKAGE, json.loads((PACKAGE / 'manifest.json').read_text(encoding='utf-8')))
    # The existing viewer's asset collector expects the MJCF directory as its
    # asset root. Adapt only this in-memory record; never rewrite the Manifest.
    variant = deepcopy(record.variant)
    variant['model']['file'] = record.model_path.name
    return replace(record, robot_directory=record.model_path.parent, variant=variant)


def selected(manufacturer, robot_id, robot_variant):
    record = candidate()
    if (manufacturer, robot_id, robot_variant) != (record.manufacturer_id, record.robot_id, record.variant_id):
        raise HTTPException(404, 'Unknown preview candidate')
    return record


@app.get('/api/preview/candidate')
def info():
    try:
        record = candidate()
        return {'manufacturer': record.manufacturer_id, 'robot_id': record.robot_id,
                'robot_variant': record.variant_id, 'dof': record.variant['dof'],
                'manifest': 'generated/g1_model_only/manifest.json'}
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get('/api/retarget/robots/viewer/browser/config')
def config(manufacturer: str, robot_id: str, robot_variant: str):
    try:
        return browser_viewer_config(selected(manufacturer, robot_id, robot_variant))
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get('/api/retarget/robots/viewer/browser/asset')
def asset(manufacturer: str, robot_id: str, robot_variant: str, path: str):
    try:
        return FileResponse(resolve_browser_asset(selected(manufacturer, robot_id, robot_variant), path))
    except (ValueError, OSError) as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get('/')
def home():
    return RedirectResponse('/prototypes/robot-registration/modal-demo.html')


@app.get('/robot-viewer/', response_class=HTMLResponse)
def embedded_viewer():
    html = (ROOT / 'app/robot-viewer/index.html').read_text(encoding='utf-8')
    return html.replace('</head>', '<style>main{min-height:0;grid-template-rows:minmax(0,1fr)}aside{overflow:auto}</style></head>')


@app.get('/retarget/', response_class=HTMLResponse)
def mapping_editor():
    html = (ROOT / 'app/retarget/index.html').read_text(encoding='utf-8')
    marker = '  initializeRetargetPage();'
    if html.count(marker) != 1:
        raise HTTPException(503, 'Retarget UI changed; preview adapter needs review')
    bootstrap = (Path(__file__).parent / 'meva-editor-bootstrap.js').read_text(encoding='utf-8')
    html = html.replace(marker, bootstrap)
    # Existing Mapping UI only. No Capsule, solver jobs or shared-config writes.
    style = '''<style>.stage-bar,meva-capsule-context,.operation-panel,.ik-condition-wrap,.data-management-panel,
    #tab-mapping>.summary,.retarget-footer,.joint-weight-input,.run-note-block,
    .mapping-panel > :has(~ .link-mapping-head),
    #changeDefaultBtn,#changeDefaultBottomBtn,#retargetNowBtn,#retargetNowBottomBtn,
    #mainRunBtn,#postRunBtn,.config-metadata,.primary-only-setting{display:none!important}
    </style>'''
    return html.replace('</head>', style + '</head>')


app.mount('/prototypes/robot-registration', StaticFiles(directory=Path(__file__).parent, html=True))
app.mount('/app/assets', StaticFiles(directory=ROOT / 'app/assets'))
app.mount('/assets', StaticFiles(directory=ROOT / 'app/assets'))
app.mount('/robot-viewer', StaticFiles(directory=ROOT / 'app/robot-viewer', html=True))
app.mount('/retarget', StaticFiles(directory=ROOT / 'app/retarget', html=True))

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=8012)
