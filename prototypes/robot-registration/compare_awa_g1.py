"""Offline Primary comparison; never registers or approves the candidate.

Only the two dependency loaders are substituted in the candidate experiment.
Target generation, preparation and Common IK are the production implementations.
"""
import sys
import json
import hashlib
from pathlib import Path
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import numpy as np
import mujoco
import preview_meva as preview
from server.retarget import primary_prepare
from server.retarget.primary_target import build_primary_target
from server.retarget.ik_solver import solve_ik_sequence
from server.retarget.check_offsets import load_approved_offsets, build_mapping_offset
from server.retarget.robot_runtime_definition import load_robot_runtime_definition

CAP = ROOT / 'workspace/users/local_user/capsules/2607010001'
CONFIG = CAP / 'retarget/g1_29dof/2611010001/2611010001_primary_config.json'


def hashes(paths):
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in paths if p.is_file()}


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    protected = list(CAP.rglob('*')) + list((ROOT/'server/robots').rglob('*'))
    protected += list((ROOT/'G1').rglob('*')) + list(preview.PACKAGE.rglob('*'))
    protected += list(preview.SETUP.rglob('*'))
    before = hashes(protected)
    out = Path(__file__).parent/'generated'/('awa_comparison_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    out.mkdir(parents=True, exist_ok=False)
    print('OUTPUT', out, flush=True)
    baseline = json.loads(CONFIG.read_text(encoding='utf-8'))
    # Preserve the saved execution conditions, including all mappings and weights.
    candidate = deepcopy(baseline)
    candidate['robot'] = preview.base_config()['robot']
    candidate['robot']['mjcf'] = str(preview.runtime(preview.base_config()).model_path)
    candidate['robot']['model_file'] = candidate['robot']['mjcf']
    rt = load_robot_runtime_definition(preview.PACKAGE, candidate['robot'])
    rt.validate_config(candidate)
    offsets, details = {}, {}
    for m in candidate['mappings']:
        link = m['target_link']
        q, detail = build_mapping_offset(rt.model, m['source_segment'], link,
            rt.retargeting.get('target_geometry', {}), rt.retargeting.get('terminal_semantics', {}),
            orientation_mode=m.get('orientation_mode', 'full'), robot_orientation=rt.orientation(link))
        offsets[link] = q
        details[link] = {'source_segment': m['source_segment'], **detail, 'offset_quaternion_wxyz': q.tolist()}
    offset_path = out/'offsets_candidate.json'
    write(offset_path, {'approved': False, 'details': details,
                       'offsets_wxyz_by_link': {k:v.tolist() for k,v in offsets.items()}})
    approved, _, _ = load_approved_offsets(CONFIG)
    offset_difference = max(float(min(np.max(np.abs(offsets[k]-approved[k])), np.max(np.abs(offsets[k]+approved[k])))) for k in offsets)
    results, models = {}, {}
    for label, cfg in [('current', baseline), ('candidate', candidate)]:
        folder = out/label
        folder.mkdir()
        config_path = folder/'config.json'
        write(config_path, cfg)
        target_path = folder/'target.npz'
        build_primary_target(cfg=cfg, repo_root=ROOT, output_path=target_path)
        kwargs = dict(config_path=config_path, cfg=cfg, repo_root=ROOT, primary_target_path=target_path)
        if label == 'candidate':
            print('EXPERIMENT ONLY: unapproved candidate offsets; production approval is unchanged', flush=True)
            with patch('server.retarget.check_offsets.load_approved_offsets', return_value=(offsets, offset_path, {})), patch.object(primary_prepare, 'load_robot_runtime_definition_for_config', return_value=rt):
                prep = primary_prepare.prepare_primary(**kwargs)
        else:
            prep = primary_prepare.prepare_primary(**kwargs)
        print(label, 'frames', len(prep.frame_specs), flush=True)
        result = solve_ik_sequence(model=prep.model, initial_configuration=prep.initial_configuration,
            frame_specs=prep.frame_specs, solver_settings=prep.solver_settings, diagnostic_keys=prep.diagnostic_keys)
        assert np.isfinite(result.qpos).all()
        np.savez_compressed(folder/'motion.npz', qpos=result.qpos, time_s=prep.time_s,
                            source_frame=prep.source_frame_float)
        results[label] = result.qpos
        models[label] = prep.model
        print(label, 'completed', result.qpos.shape, flush=True)
    a,b = results['current'], results['candidate']
    assert a.shape == b.shape
    names = lambda m: [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT,i) for i in range(m.njnt)]
    assert names(models['current']) == names(models['candidate'])
    fk = {}
    for label in results:
        data = mujoco.MjData(models[label])
        positions=[]
        for q in results[label]:
            data.qpos[:]=q
            mujoco.mj_forward(models[label],data)
            positions.append(data.xpos.copy())
        fk[label]=np.asarray(positions)
    after = hashes(protected)
    assert before == after, 'Protected inputs changed'
    report = dict(stage='primary', source_config=str(CONFIG.relative_to(ROOT)),
        frame_range=baseline['frame_range'], sampling=baseline['sampling'], frames=len(a),
        offset_max_abs_difference=offset_difference, qpos_max_abs_difference=float(np.max(np.abs(a-b))),
        joint_max_difference_deg=float(np.max(np.abs(a[:,7:]-b[:,7:]))*180/np.pi),
        body_position_max_difference_m=float(np.max(np.abs(fk['current']-fk['candidate']))),
        protected_files=len(before), protected_files_unchanged=True, candidate_approved=False,
        limitations=['Primary only; Main/Post not run', 'No visual review',
                      'Offline dependency injection, not production registration',
                      'Uses saved Awa mappings/weights, not editor draft mappings'])
    write(out/'input_hashes.json',before)
    write(out/'report.json',report)
    print(json.dumps(report, ensure_ascii=False, indent=2),flush=True)


if __name__ == '__main__':
    main()
