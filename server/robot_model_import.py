"""Offline, model-only MJCF import experiment. Does not publish to the registry."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from server.robot_browser_viewer import browser_viewer_asset_paths
from server.robot_registry import RobotVariant, _required_id, _validate_manifest, resolve_variant
from server.retarget.robot_runtime_definition import load_robot_runtime_definition


def hashes(directory: Path) -> dict[str, str]:
    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(directory.rglob('*')) if p.is_file()}


def write_json(path: Path, value: dict) -> None:
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def record_for(directory: Path, manifest: dict) -> RobotVariant:
    entry = {'manufacturer_id': manifest['manufacturer']['id'],
             'robot_id': manifest['robot']['id']}
    variants = _validate_manifest(manifest, manifest_path=directory / 'manifest.json',
                                  catalog_entry=entry, validate_meva=False)
    return RobotVariant(directory, entry['manufacturer_id'], manifest['manufacturer']['name'],
                        entry['robot_id'], manifest['robot']['name'], 'manifest.json',
                        directory / 'manifest.json', directory, True, variants[0])


def generate(source: Path, model_file: str, output: Path, *, manufacturer: str,
             robot: str, variant: str) -> RobotVariant:
    """Generate a separate package; never overwrite an existing destination.

    Initial scope: one root-level MJCF, one free root and named hinge joints.
    Includes/plugins and advanced asset layouts are explicitly unsupported.
    """
    source, output = source.resolve(), output.resolve()
    protected = Path(__file__).resolve().parent / 'robots'
    if (output == source or source in output.parents or output in source.parents
            or output == protected or protected in output.parents or output in protected.parents):
        raise ValueError('Output must be separate from source and registered models')
    if output.exists():
        raise FileExistsError(f'Output already exists: {output}')
    for value in (manufacturer, robot, variant):
        _required_id(value, 'import identity')
    if Path(model_file).name != model_file or not model_file.endswith('.xml'):
        raise ValueError('Select a root-level MJCF .xml file')
    model_path = source / model_file
    document = ET.parse(model_path).getroot()
    if (document.tag != 'mujoco' or document.find('.//include') is not None
            or document.find('.//plugin') is not None):
        raise ValueError('Only standalone MJCF without includes/plugins is supported')
    if any(key.startswith('file') and key != 'file'
           for element in document.iter() for key in element.attrib):
        raise ValueError('Multi-file assets are not supported in this first importer')
    compiler = document.find('compiler')
    if compiler is not None and (compiler.get('assetdir') or compiler.get('strippath') == 'true'):
        raise ValueError('assetdir/strippath layouts are not supported in this first importer')
    # Reuse the existing viewer dependency/path checks before MuJoCo reads files.
    stub = RobotVariant(source, manufacturer, manufacturer, robot, robot, 'manifest.json',
                        source / 'manifest.json', source, True,
                        {'model': {'file': model_file}})
    dependencies = browser_viewer_asset_paths(stub)
    payloads = {name: (source / name).read_bytes() for name in dependencies}
    model = mujoco.MjModel.from_xml_path(str(model_path))
    roots = [i for i in range(1, model.nbody) if model.body_parentid[i] == 0]
    free = [i for i in range(model.njnt) if model.jnt_type[i] == mujoco.mjtJoint.mjJNT_FREE]
    hinges = [i for i in range(model.njnt) if model.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE]
    if (len(roots) != 1 or len(free) != 1 or model.jnt_bodyid[free[0]] != roots[0]
            or len(hinges) + 1 != model.njnt or not hinges or model.neq):
        raise ValueError('Requires one free root, hinge joints, and no equality constraints')
    names = [mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, i) for i in hinges]
    body_names = [mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, i)
                  for i in range(1, model.nbody)]
    if not all(names) or not all(body_names):
        raise ValueError('All bodies and output joints must be named')
    if not np.isfinite(model.qpos0).all():
        raise ValueError('Non-finite initial pose')
    manifest = {'schema_version': '1.0',
                'manufacturer': {'id': manufacturer, 'name': manufacturer},
                'robot': {'id': robot, 'name': robot},
                'variants': [{'id': variant, 'name': variant, 'enabled': False,
                              'model': {'format': 'mjcf', 'file': 'runtime/' + model_file},
                              'dof': len(hinges), 'root_body': body_names[roots[0] - 1],
                              'floating_base': True, 'initial_pose': {'type': 'model_default'},
                              'output_joint_order': names}]}
    output.mkdir(parents=True, exist_ok=False)
    for name, data in payloads.items():
        target = output / 'runtime' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(data)
    record = record_for(output, manifest)
    runtime = load_robot_runtime_definition(output, record.runtime_robot(output), validate_meva=False)
    data = mujoco.MjData(runtime.model)
    mujoco.mj_forward(runtime.model, data)
    if not np.isfinite(data.xpos).all() or not np.isfinite(data.xmat).all():
        raise ValueError('Non-finite initial FK; unpublished output retained for diagnosis')
    write_json(output / 'manifest.json', manifest)
    write_json(output / 'generation.json', {
        'status': 'model_only', 'mujoco_version': mujoco.__version__,
        'source_model': model_file, 'conversion': 'none; byte-exact dependency copies',
        'source_sha256': {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()},
        'nq': model.nq, 'nv': model.nv, 'initial_qpos': runtime.initial_qpos.tolist(),
        'not_generated': ['MEVA mapping', 'offsets', 'body axes', 'contact points'],
    })
    return record


def compare(candidate: RobotVariant, baseline: RobotVariant) -> dict:
    runtimes = [load_robot_runtime_definition(r.repository_root_path,
                 r.runtime_robot(r.repository_root_path), validate_meva=False)
                for r in (candidate, baseline)]
    a, b = runtimes
    checks = {key: getattr(a, key) == getattr(b, key) for key in
              ('body_names', 'joint_names', 'output_joint_names', 'root_body', 'floating_base')}
    fields = ('body_parentid', 'body_pos', 'body_quat', 'jnt_type', 'jnt_bodyid',
              'jnt_axis', 'jnt_pos', 'jnt_range', 'jnt_limited', 'jnt_qposadr', 'qpos0')
    for field in fields:
        checks[field] = bool(np.array_equal(getattr(a.model, field), getattr(b.model, field)))
    checks['initial_qpos'] = bool(np.array_equal(a.initial_qpos, b.initial_qpos))
    result = {'structure': checks, 'fk_status': 'not_run', 'tolerance': 1e-8,
              'scope': 'model structure/initial pose/body FK only; no MEVA or IK comparison'}
    if not all(checks.values()):
        result['pass'] = False
        return result
    poses = [a.initial_qpos.copy()]
    for name in a.output_joint_names:
        joint = mujoco.mj_name2id(a.model, mujoco.mjtObj.mjOBJ_JOINT, name)
        lo, hi = a.model.jnt_range[joint] if a.model.jnt_limited[joint] else (-1., 1.)
        for value in (lo, (lo + hi) / 2, hi):
            pose = a.initial_qpos.copy()
            pose[a.model.jnt_qposadr[joint]] = value
            poses.append(pose)
    max_position = max_rotation_matrix = 0.
    for pose in poses:
        data = [mujoco.MjData(r.model) for r in runtimes]
        for r, d in zip(runtimes, data):
            d.qpos[:] = pose
            mujoco.mj_forward(r.model, d)
            if not np.isfinite(d.xpos).all() or not np.isfinite(d.xmat).all():
                raise ValueError('Non-finite FK during comparison')
        max_position = max(max_position, float(np.max(np.abs(data[0].xpos - data[1].xpos))))
        max_rotation_matrix = max(max_rotation_matrix, float(np.max(np.abs(data[0].xmat - data[1].xmat))))
    result.update(fk_status='pass' if max(max_position, max_rotation_matrix) <= 1e-8 else 'fail',
                  poses=len(poses), max_position_error_m=max_position,
                  max_rotation_matrix_element_error=max_rotation_matrix)
    result['pass'] = result['fk_status'] == 'pass'
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('source', 'model', 'output', 'manufacturer', 'robot', 'variant', 'compare_variant'):
        parser.add_argument('--' + flag.replace('_', '-'), required=True)
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[1]
    source, output = Path(args.source).resolve(), Path(args.output).resolve()
    baseline = resolve_variant(args.compare_variant, root=repository)
    protected = {'source': source, 'registered_models': repository / 'server' / 'robots'}
    before = {name: hashes(path) for name, path in protected.items()}
    candidate = generate(source, args.model, output, manufacturer=args.manufacturer,
                         robot=args.robot, variant=args.variant)
    result = compare(candidate, baseline)
    result['baseline_variant'] = baseline.variant_id
    result['preserved'] = {name: before[name] == hashes(path) for name, path in protected.items()}
    result['pass'] = result['pass'] and all(result['preserved'].values())
    write_json(output / 'comparison.json', result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result['pass']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
