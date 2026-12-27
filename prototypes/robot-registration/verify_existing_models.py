"""Read-only investigation. Run with repository .venv Python -B; JSON to stdout.
No model conversion output, offset caches, jobs or workspace data are written.
"""
from pathlib import Path
import sys
import json
import hashlib
import copy
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import numpy as np
import mujoco
from server.robot_registry import resolve_variant
from server.robot_browser_viewer import browser_viewer_asset_paths
from server.retarget.robot_runtime_definition import load_robot_runtime_definition
from server.retarget.check_offsets import (
    build_mapping_offset, offset_fingerprint, canonical_geometry_hash,
    MEVA_TERMINAL_SEMANTICS,
)
from server.ik_contract import canonical_json_sha256


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect(variant):
    record = resolve_variant(variant, root=ROOT)
    asset_paths = [record.robot_directory / p for p in browser_viewer_asset_paths(record)]
    urdf = record.robot_directory / record.variant['source']['urdf']
    tracked = set(asset_paths + [record.manifest_path, record.approved_meva_offset_path, urdf])
    before = {p: sha(p) for p in tracked}
    rt = load_robot_runtime_definition(ROOT, record.runtime_robot(ROOT))
    m = rt.model
    data = mujoco.MjData(m)
    data.qpos[:] = rt.initial_qpos
    mujoco.mj_forward(m, data)
    hinge_ids = [i for i in range(m.njnt) if m.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE]
    initial_range_errors, checks = [], []
    for i in hinge_ids:
        adr = m.jnt_qposadr[i]
        initial = float(rt.initial_qpos[adr])
        lo, hi = map(float, m.jnt_range[i])
        limited = bool(m.jnt_limited[i])
        if limited and not lo - 1e-9 <= initial <= hi + 1e-9:
            initial_range_errors.append(rt.joint_names[i])
        values = [initial + 0.1] if not limited else [lo, (lo + hi) / 2, hi]
        baseline = data.xmat.copy()
        deltas = []
        finite = True
        for value in values:
            data.qpos[:] = rt.initial_qpos
            data.qpos[adr] = value
            mujoco.mj_forward(m, data)
            finite &= bool(np.isfinite(data.xpos).all() and np.isfinite(data.xmat).all())
            deltas.append(float(np.max(np.abs(data.xmat - baseline))))
        checks.append({'joint': rt.joint_names[i], 'range_rad': [lo, hi],
                       'axis_norm': float(np.linalg.norm(m.jnt_axis[i])),
                       'finite_fk': finite, 'rotation_changes': max(deltas) > 1e-9})
        data.qpos[:] = rt.initial_qpos
        mujoco.mj_forward(m, data)
    xml = ET.parse(urdf).getroot()
    meshes = [x.attrib.get('filename', '') for x in xml.findall('.//mesh')]
    missing, package = [], []
    for filename in sorted(set(meshes)):
        if '://' in filename:
            package.append(filename)
        elif not (urdf.parent / filename).is_file():
            missing.append(filename)
    try:
        um = mujoco.MjModel.from_xml_path(str(urdf))
        urdf_compile = {'ok': True, 'nq': um.nq, 'njnt': um.njnt, 'ngeom': um.ngeom}
    except Exception as exc:
        urdf_compile = {'ok': False, 'error': str(exc)}
    asset = json.loads(record.approved_meva_offset_path.read_text(encoding='utf-8'))
    base = asset['fingerprint']['mappings']
    mapping_cfg = {'mappings': base}
    rt.validate_config(mapping_cfg)
    fp = offset_fingerprint(mapping_cfg, record.model_path,
        geometry_hash=canonical_geometry_hash(terminal_semantics=MEVA_TERMINAL_SEMANTICS),
        robot_retargeting=rt.retargeting)
    fingerprint = {k: fp[k] == asset['fingerprint'].get(k) for k in fp if k != 'mappings'}
    entries = [(x, asset['offsets_wxyz_by_link'][x['target_link']]) for x in base]
    entries += [(x, x['offset_wxyz']) for x in asset.get('mapping_offset_variants', [])]
    offset_errors = []
    for entry, saved in entries:
        rt.validate_config({'mappings': [entry]})
        q, _ = build_mapping_offset(m, entry['source_segment'], entry['target_link'],
            rt.retargeting.get('target_geometry', {}), rt.retargeting.get('terminal_semantics', {}),
            orientation_mode=entry.get('orientation_mode', 'full'),
            robot_orientation=rt.orientation(entry['target_link']))
        saved = np.asarray(saved, dtype=float)
        saved /= np.linalg.norm(saved)
        offset_errors.append(float(min(np.linalg.norm(q-saved), np.linalg.norm(q+saved))))
    faults = {}
    try:
        rt.validate_config({'mappings': [{'source_segment': 'Pelvis', 'target_link': '__missing_body__'}]})
        faults['missing_body'] = {'rejected': False}
    except Exception as exc:
        faults['missing_body'] = {'rejected': True, 'message': str(exc)}
    modified = copy.deepcopy(record.runtime_robot(ROOT))
    modified['retargeting'].setdefault('target_geometry', {})[rt.root_body] = {'type': 'local_vector', 'vector': [0, 0, 0]}
    try:
        load_robot_runtime_definition(ROOT, modified)
        faults['zero_axis'] = {'rejected': False}
    except Exception as exc:
        faults['zero_axis'] = {'rejected': True, 'message': str(exc)}
    foot = {}
    for side in ('left', 'right'):
        f = rt.foot_contacts[side]
        bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f['body'])
        p = np.asarray([x['local_position'] for x in f['support_points']])
        world = p @ data.xmat[bid].reshape(3, 3).T + data.xpos[bid]
        foot[side] = {'count': len(p), 'finite': bool(np.isfinite(world).all()),
                      'world_z_range_m': [float(world[:, 2].min()), float(world[:, 2].max())]}
    return {'variant': variant, 'model': str(record.model_path.relative_to(ROOT)),
        'assets': len(asset_paths), 'hashed_files': len(tracked),
        'nq': m.nq, 'nv': m.nv, 'bodies': m.nbody-1, 'joints': m.njnt,
        'hinges': len(hinge_ids), 'meshes': m.nmesh, 'geoms': m.ngeom,
        'free_joints': int(sum(m.jnt_type == mujoco.mjtJoint.mjJNT_FREE)),
        'initial_qpos_finite': bool(np.isfinite(rt.initial_qpos).all()),
        'initial_range_errors': initial_range_errors, 'joint_checks': checks,
        'orientation_bodies': sum(x.primary_axis is not None for x in rt.orientations.values()),
        'feet': foot, 'urdf': {'path': str(urdf.relative_to(ROOT)), 'links': len(xml.findall('link')),
        'joints': len(xml.findall('joint')), 'missing_mesh_paths': missing,
        'uri_references': package, 'direct_compile': urdf_compile},
        'asset_hash_matches': canonical_json_sha256(record.approved_meva_offset_path) == record.approved_meva_offset_sha256,
        'offset_fingerprint': fingerprint, 'offset_count': len(entries),
        'offset_max_sign_invariant_error': max(offset_errors), 'in_memory_fault_checks': faults,
        'input_files_unchanged': all(sha(p) == digest for p, digest in before.items())}


if __name__ == '__main__':
    output = {'mujoco_version': mujoco.__version__, 'robots': []}
    for variant in ('g1_29dof', 'k1_22dof'):
        try:
            output['robots'].append(inspect(variant))
        except Exception as exc:
            output['robots'].append({'variant': variant, 'error': str(exc)})
    print(json.dumps(output, ensure_ascii=False, indent=2))
