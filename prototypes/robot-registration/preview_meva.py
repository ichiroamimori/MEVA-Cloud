"""Candidate-only mapping/offset editing, using the existing Retarget UI."""
import json
import math
from copy import deepcopy
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from server.robot_model_import import record_for, write_json
from server.retarget.robot_runtime_definition import load_robot_runtime_definition
from server.retarget.robot_model_info import robot_model_metadata_from_runtime
from server.retarget.check_offsets import (build_mapping_offset, offset_fingerprint,
    canonical_geometry_hash, MEVA_TERMINAL_SEMANTICS, ALGORITHM_VERSION, CANONICAL_GEOMETRY_VERSION)
from server.ik_contract import canonical_json_sha256

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = Path(__file__).parent / 'generated/g1_model_only'
SETUP = Path(__file__).parent / 'generated/g1_meva_setup'
REVISIONS = SETUP / 'revisions'
router = APIRouter()


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def base_config():
    record = record_for(PACKAGE, read(PACKAGE / 'manifest.json'))
    cfg = read(ROOT / 'server/retarget_assets/configs/meva/unitree/g1_29dof/primary_standard.json')
    ui = deepcopy(cfg['robot'].get('ui', {}))
    cfg['robot'] = record.runtime_robot(PACKAGE)
    cfg['robot']['ui'] = ui
    cfg['robot']['retargeting'] = read(SETUP / 'legacy_g1_semantics.json')
    by_target = {m['target_link']: m for m in cfg.get('mappings', [])}
    cfg['mappings'] = [{**by_target.get(m['target_link'], {'orientation_weight': 1, 'position_weight': 0}), **m}
                       for m in read(SETUP / 'mapping_candidate.json')['mappings']]
    cfg['name'] = 'G1 candidate — unapproved'
    # No real Capsule/source/output is associated with this editor.
    cfg.pop('output', None)
    cfg['source'] = {'type': 'meva', 'sampling_rate_hz': 100}
    return cfg


def current_config():
    cfg = base_config()
    completed = sorted(REVISIONS.glob('*/report.json')) if REVISIONS.exists() else []
    if completed:
        cfg['mappings'] = read(completed[-1].parent / 'config.json')['mappings']
    return cfg


def runtime(cfg):
    return load_robot_runtime_definition(PACKAGE, cfg['robot'])


def validate_mappings(cfg, mappings):
    if not isinstance(mappings, list) or not mappings or len(mappings) > 100:
        raise ValueError('Provide 1–100 mappings')
    seen = set()
    for mapping in mappings:
        if not isinstance(mapping, dict):
            raise ValueError('Mapping must be an object')
        target = mapping.get('target_link')
        if not isinstance(target, str) or target in seen:
            raise ValueError('Missing or duplicate target Body')
        seen.add(target)
        for key, value in mapping.items():
            if 'weight' in key:
                values = value.values() if isinstance(value, dict) else value if isinstance(value, list) else [value]
                if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in values):
                    raise ValueError('Weights must be finite and non-negative')
    cfg['mappings'] = deepcopy(mappings)
    rt = runtime(cfg)
    rt.validate_config(cfg)
    return rt


@router.get('/api/preview/meva')
def load():
    cfg = base_config()
    completed = sorted(REVISIONS.glob('*/report.json')) if REVISIONS.exists() else []
    if completed:
        cfg['mappings'] = read(completed[-1].parent / 'config.json')['mappings']
    offsets = read(completed[-1].parent / 'offsets_candidate.json') if completed else read(SETUP / 'offsets_candidate.json')
    return {'config': cfg, 'robot_model': robot_model_metadata_from_runtime(runtime(cfg), cfg),
            'status': 'needs_review', 'approved': False, 'offset_review': review_rows(cfg, offsets)}


def review_rows(cfg, offsets):
    return [{'source': m['source_segment'], 'target': m['target_link'],
             'mode': m.get('orientation_mode', 'full'),
             'quaternion_wxyz': offsets['offsets_wxyz_by_link'][m['target_link']]}
            for m in cfg['mappings']]


def save_revision(mappings, destination=None):
    cfg = base_config()
    rt = validate_mappings(cfg, mappings)
    geometry = canonical_geometry_hash(terminal_semantics=MEVA_TERMINAL_SEMANTICS)
    asset = {'schema_version': '2.1', 'algorithm': ALGORITHM_VERSION,
             'meva_canonical_geometry_version': CANONICAL_GEOMETRY_VERSION,
             'meva_canonical_geometry_sha256': geometry,
             'robot_mjcf': rt.model_path.relative_to(ROOT).as_posix(),
             'fingerprint': offset_fingerprint(cfg, rt.model_path, geometry_hash=geometry, robot_retargeting=rt.retargeting),
             'offsets_wxyz_by_link': {}, 'details': {}}
    for m in cfg['mappings']:
        target = m['target_link']
        q, detail = build_mapping_offset(rt.model, m['source_segment'], target,
            rt.retargeting.get('target_geometry', {}), rt.retargeting.get('terminal_semantics', {}),
            orientation_mode=m.get('orientation_mode', 'full'), robot_orientation=rt.orientation(target))
        asset['offsets_wxyz_by_link'][target] = q.tolist()
        asset['details'][target] = {'source_segment': m['source_segment'], **detail, 'offset_quaternion_wxyz': q.tolist()}
    revision = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '_' + uuid4().hex[:8]
    folder = (destination or REVISIONS) / revision
    folder.mkdir(parents=True, exist_ok=False)
    write_json(folder / 'config.json', cfg)
    write_json(folder / 'offsets_candidate.json', asset)
    report = {'revision': revision, 'status': 'needs_review', 'approved': False,
              'mapping_count': len(mappings), 'config_sha256': canonical_json_sha256(folder / 'config.json'),
              'offset_sha256': canonical_json_sha256(folder / 'offsets_candidate.json'),
              'semantics_sha256': canonical_json_sha256(SETUP / 'legacy_g1_semantics.json'),
              'not_done': ['motion validation', 'approval', 'retarget execution'],
              'offset_review': review_rows(cfg, asset),
              'provenance': 'UI mappings; weights/settings initially derived from current G1 Primary Standard'}
    write_json(folder / 'report.json', report)  # Completion marker, written last.
    return report


@router.post('/api/preview/meva/save')
async def save(request: Request):
    origin = request.headers.get('origin')
    if origin and origin != str(request.base_url).rstrip('/'):
        raise HTTPException(403, 'Cross-origin writes are not allowed')
    try:
        body = await request.json()
        return await run_in_threadpool(save_revision, body.get('mappings'))
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/api/retarget/analytic-joint-target/detect')
async def detect(request: Request):
    try:
        body = await request.json()
        def metadata():
            cfg = base_config()
            rt = validate_mappings(cfg, body['config']['mappings'])
            return robot_model_metadata_from_runtime(rt, cfg)
        meta = await run_in_threadpool(metadata)
        return {'clusters': meta['analytic_joint_clusters'], 'target_joints': meta['analytic_joint_target_joints'],
                'axial_joints': meta['analytic_joint_axial_joints']}
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc
