"""Prepare an unapproved MEVA setup beside the model-only G1 package."""
from pathlib import Path
import sys
import json
from copy import deepcopy

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import numpy as np
from server.robot_model_import import record_for, compare, hashes, write_json
from server.robot_registry import resolve_variant
from server.retarget.robot_runtime_definition import load_robot_runtime_definition
from server.retarget.check_offsets import (
    build_mapping_offset, offset_fingerprint, canonical_geometry_hash,
    MEVA_TERMINAL_SEMANTICS, ALGORITHM_VERSION, CANONICAL_GEOMETRY_VERSION,
)

PACKAGE = Path(__file__).parent / 'generated/g1_model_only'
OUTPUT = Path(__file__).parent / 'generated/g1_meva_setup'


def equivalent(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(equivalent(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(equivalent(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return bool(np.isclose(a, b, atol=1e-10, rtol=0))
    return a == b


def prepare():
    if OUTPUT.exists():
        raise FileExistsError(f'Refusing to overwrite {OUTPUT}')
    protected = [ROOT / 'G1', ROOT / 'server/robots', PACKAGE]
    before = [hashes(p) for p in protected]
    baseline = resolve_variant('g1_29dof', root=ROOT)
    manifest = json.loads((PACKAGE / 'manifest.json').read_text(encoding='utf-8'))
    candidate = record_for(PACKAGE, manifest)
    structural = compare(candidate, baseline)
    if not structural['pass']:
        raise ValueError('Candidate does not match baseline; cannot transfer G1 settings')
    semantics = deepcopy(baseline.variant['retargeting'])
    saved = json.loads(baseline.approved_meva_offset_path.read_text(encoding='utf-8'))
    mappings = deepcopy(saved['fingerprint']['mappings'])
    runtime_robot = candidate.runtime_robot(PACKAGE)
    # Compatibility overlay in memory only: the model-only Manifest stays pure.
    runtime_robot['retargeting'] = semantics
    runtime = load_robot_runtime_definition(PACKAGE, runtime_robot)
    runtime.validate_config({'mappings': mappings})
    geometry_hash = canonical_geometry_hash(terminal_semantics=MEVA_TERMINAL_SEMANTICS)
    asset = {'schema_version': '2.1', 'algorithm': ALGORITHM_VERSION,
             'meva_canonical_geometry_version': CANONICAL_GEOMETRY_VERSION,
             'meva_canonical_geometry_sha256': geometry_hash,
             'robot_mjcf': candidate.model_path.relative_to(ROOT).as_posix(),
             'fingerprint': offset_fingerprint({'mappings': mappings}, candidate.model_path,
                 geometry_hash=geometry_hash, robot_retargeting=semantics),
             'offsets_wxyz_by_link': {}, 'details': {}, 'mapping_offset_variants': []}
    checks = []
    entries = [(m, saved['offsets_wxyz_by_link'][m['target_link']], saved['details'][m['target_link']], False)
               for m in mappings]
    entries += [(m, m['offset_wxyz'], m['details'], True) for m in saved.get('mapping_offset_variants', [])]
    for mapping, reference, reference_details, extra in entries:
        runtime.validate_config({'mappings': [mapping]})
        source, target = mapping['source_segment'], mapping['target_link']
        q, details = build_mapping_offset(runtime.model, source, target,
            semantics.get('target_geometry', {}), semantics.get('terminal_semantics', {}),
            orientation_mode=mapping.get('orientation_mode', 'full'),
            robot_orientation=runtime.orientation(target))
        details = {'source_segment': source, **details, 'offset_quaternion_wxyz': q.tolist()}
        ref = np.asarray(reference, dtype=float); ref /= np.linalg.norm(ref)
        error = float(min(np.linalg.norm(q-ref), np.linalg.norm(q+ref)))
        details_match = equivalent(details, reference_details)
        checks.append({'source': source, 'target': target, 'mode': mapping.get('orientation_mode', 'full'),
                       'quaternion_error': error, 'details_match': details_match})
        if extra:
            asset['mapping_offset_variants'].append({k: mapping[k] for k in
                ('source_segment', 'target_link', 'orientation_mode')})
            asset['mapping_offset_variants'][-1].update(offset_wxyz=q.tolist(), details=details)
        else:
            asset['offsets_wxyz_by_link'][target] = q.tolist()
            asset['details'][target] = details
    preserved = before == [hashes(p) for p in protected]
    fingerprint_match = equivalent(asset['fingerprint'], saved['fingerprint'])
    passed = preserved and fingerprint_match and all(c['quaternion_error'] <= 1e-10 and c['details_match'] for c in checks)
    if not passed:
        raise ValueError(json.dumps({'checks': checks, 'preserved': preserved, 'fingerprint_match': fingerprint_match}))
    OUTPUT.mkdir()
    write_json(OUTPUT / 'legacy_g1_semantics.json', semantics)
    write_json(OUTPUT / 'mapping_candidate.json', {'mappings': mappings,
        'note': 'Mapping identities/modes only. Solver weights and motion input are not configured.'})
    write_json(OUTPUT / 'offsets_candidate.json', asset)
    report = {'status': 'needs_review', 'approved': False, 'pass': passed,
              'baseline_variant': baseline.variant_id, 'candidate_variant': candidate.variant_id,
              'copied': ['legacy retargeting semantics (includes MEVA landmarks)', 'mapping identities and modes'],
              'computed': ['offset quaternions', 'offset details', 'fingerprint'],
              'fingerprint_match': fingerprint_match, 'checks': checks, 'protected_files_unchanged': preserved,
              'source_hashes': {'manifest': before[1].get('unitree/g1/manifest.json'),
                                'approved_offsets': before[1].get('unitree/g1/retarget_assets/meva/approved_offsets.json')},
              'not_done': ['UI mapping editing', 'pose/motion review', 'approval', 'retarget execution'],
              'structure_comparison': structural}
    write_json(OUTPUT / 'setup_report.json', report)
    print(json.dumps({'output': str(OUTPUT), 'offsets': len(checks), 'max_error': max(c['quaternion_error'] for c in checks),
                      'details_match': all(c['details_match'] for c in checks), 'approved': False, 'preserved': preserved}))


if __name__ == '__main__':
    prepare()
