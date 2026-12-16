"""Ordered pair synchronization. Computation adapters are independent of HTTP."""
import csv
import hashlib
import json
import threading
import uuid
from pathlib import Path
import numpy as np
import pandas as pd
from server.capsule_data import external_view_numbers, owner
from server.retarget_config_store import workspace_root
from .storage import read, atomic_json, within, capsule_path
from .readers import meva_csv, sensor_csv
from .resampling import grid, interpolate
from .synchronization import estimate_offset
from .selected_pose_sync import SEGMENTS, validate_segments, estimate_selected


def state_path(cap):
    return Path(cap)/'preprocessing/synchronization/state.json'


def devices(cap):
    sourcecap = owner(cap)
    registry = sourcecap/'sources/source.json'
    result = []
    for key, spec in (read(registry).get('sources', {}) if registry.is_file() else {}).items():
        directory = within(sourcecap/'sources', key)
        kind = spec['type'].upper()
        if kind == 'MEVA':
            for path in sorted(directory.glob('*.csv')):
                result.append(dict(id=key+'/'+path.name, type=kind, name=path.stem, path=path.relative_to(sourcecap).as_posix(), imu=True, video=False))
        elif kind == 'NEON':
            result.append(dict(id=key, type=kind, name=key.removeprefix('neon_'), path=directory.relative_to(sourcecap).as_posix(), imu=(directory/'imu.csv').is_file(), video=any(directory.glob('*Scene*.mp4'))))
        elif kind == 'VIDEO':
            for path in sorted(directory.rglob('*')):
                if path.is_file() and path.suffix.lower() in {'.mp4', '.mts', '.m2ts', '.mov'}:
                    result.append(dict(id=key+'/'+path.relative_to(directory).as_posix(), type=kind, name=path.stem, path=path.relative_to(sourcecap).as_posix(), imu=False, video=True))
    external = [entry for entry in result if entry['type'] == 'VIDEO']
    numbers = external_view_numbers(cap, (entry['path'] for entry in external))
    for entry in external:
        entry['media_number'] = numbers[entry['path']]
    return result


def signature(cap, entries):
    values = []
    for entry in entries:
        path = within(owner(cap), entry['path'])
        paths = [path] if path.is_file() else [p for p in path.rglob('*') if p.is_file()]
        for p in sorted(paths):
            stat = p.stat()
            values.append((p.relative_to(owner(cap)).as_posix(), stat.st_size, stat.st_mtime_ns))
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def configuration(step):
    return {key: step.get(key, [] if key in {'signals','segments'} else '') for key in ('reference','target','method','signals','segments')}


def validate_plan(plan, entries, settings_until=None):
    lookup = {d['id']:d for d in entries}
    if not 1 <= len(plan) <= max(1, len(entries)-1):
        raise ValueError('Add one pair per new device.')
    root = plan[0].get('reference')
    if root not in lookup or lookup[root]['type'] not in {'NEON','MEVA'}:
        raise ValueError('The first reference must be MEVA or NEON.')
    connected = {root}
    for step_index, step in enumerate(plan):
        a, b = lookup.get(step.get('reference')), lookup.get(step.get('target'))
        if a is None or b is None or a['id'] not in connected or b['id'] in connected:
            raise ValueError('Each pair must link an earlier device to a new device.')
        method = step.get('method')
        kinds = {a['type'],b['type']}
        if method == 'imu':
            if kinds != {'MEVA','NEON'} or not a['imu'] or not b['imu']:
                raise ValueError('IMU Method currently requires MEVA and NEON.')
            signals = step.get('signals', [])
            if (settings_until is None or step_index <= settings_until) and (not signals or len(set(signals)) != len(signals) or any(s not in {'gyro','acc'} for s in signals)):
                raise ValueError('Select Gyro and/or Acc.')
        elif method == 'mp':
            if kinds != {'MEVA','VIDEO'}:
                raise ValueError('MP Method requires MEVA and an external camera.')
            if settings_until is None or step_index <= settings_until:
                validate_segments(step.get('segments', []))
        elif method == 'led':
            if not a['video'] or not b['video']:
                raise ValueError('LED Method requires video on both devices.')
        elif method != 'manual':
            raise ValueError('Unknown synchronization method.')
        connected.add(b['id'])
    return lookup


def load_state(cap):
    path = state_path(cap)
    if not path.is_file():
        return None
    state = read(path)
    if state.get('source_signature') != signature(cap, devices(cap)):
        return None
    return state


def context_data(cap):
    entries = devices(cap)
    from . import jobs
    return dict(devices=entries, segments=list(SEGMENTS), state=load_state(cap), active_job=jobs.ACTIVE.get(cap.name))


def estimate_imu(meva_path, neon_path, signals):
    pre, columns, data = meva_csv(meva_path)
    _, times, values = sensor_csv(neon_path/'imu.csv')
    regular = grid(times[0], times[-1], 100)
    neon, valid = interpolate(times, values, regular)
    reports = []
    for signal in signals:
        indices = [columns.index('HeadIMU_'+('gyr' if signal=='gyro' else 'acc')+'_'+axis) for axis in 'xyz']
        motion = data[:, indices]
        observed = neon[:, :3] if signal=='gyro' else neon[:, 3:6]
        report = estimate_offset(np.nan_to_num(observed), motion, valid)
        reports.append(dict(signal=signal, **report))
    offsets = [r['lag_samples'] for r in reports]
    if max(offsets)-min(offsets) > 5:
        raise ValueError('Acc and Gyro estimates disagree by more than 0.05 seconds.')
    lag = int(np.rint(np.median(offsets)))
    return dict(reports[0], lag_samples=lag, offset_seconds=lag/100, selected_signals=signals, signal_reports=reports), int(times[0]), (pre,columns,data)


def write_aligned_meva(path, raw, start_ns):
    pre, columns, values = raw
    with path.open('x', encoding='utf-8', newline='') as f:
        out = csv.writer(f)
        out.writerows(pre)
        out.writerow(['timestamp [ns]']+columns[1:])
        for index, row in enumerate(values):
            out.writerow([str(start_ns+index*10_000_000)]+row[1:].tolist())


def analyze_video(video, meva, cache, segments, progress):
    from .external_sync import model_path, digest
    from . import pose_features
    from .video import external_to_mp4, probe
    cache.mkdir(parents=True, exist_ok=True)
    progress('Preparing the external camera video')
    converted = cache/'converted.mp4'
    conversion = cache/'conversion.json'
    sha = digest(video)
    if not converted.is_file() or not conversion.is_file() or read(conversion).get('sha256') != sha:
        candidate = cache/('converted.'+uuid.uuid4().hex+'.mp4')
        external_to_mp4(video, candidate)
        candidate.replace(converted)
        atomic_json(conversion, dict(sha256=sha))
    model = model_path()
    pose_stamp = dict(video_sha256=digest(converted), model_sha256=digest(model), scale=.5)
    stamp_path, pose_path = cache/'pose_signature.json', cache/'video_pose.csv'
    old_path = cache/'signature.json'
    previous = read(stamp_path) if stamp_path.exists() else read(old_path) if old_path.exists() else {}
    if not pose_path.is_file() or any(previous.get(k)!=v for k,v in pose_stamp.items()):
        progress('MediaPipe: analyzing video frames')
        pose = pose_features.extract(converted, model, cache, False, .5)
    else:
        pose = pd.read_csv(pose_path)
    atomic_json(stamp_path, pose_stamp)
    stream = next(s for s in probe(converted)['streams'] if s['codec_type']=='video')
    progress('Matching the selected MP segments')
    report = estimate_selected(pose, pd.read_csv(meva, skiprows=7), stream['width'], stream['height'], segments)
    return report, pose, converted


def execute_pair(cap, plan, index, previous, output, progress):
    entries = devices(cap)
    lookup = validate_plan(plan, entries, index)
    step = plan[index]
    a, b = lookup[step['reference']], lookup[step['target']]
    prefix = []
    if index:
        if not previous or len(previous['pairs']) < index:
            raise ValueError('Synchronize the earlier pairs first.')
        for i in range(index):
            saved = previous['pairs'][i]
            if not saved.get('result') or configuration(saved) != configuration(plan[i]):
                raise ValueError('An earlier pair changed. Synchronize it again first.')
            prefix.append(saved)
    sourcecap = owner(cap)
    connected = {plan[0]['reference']} | {p['target'] for p in prefix}
    origins = {} if not prefix else {k:v for k,v in previous['origins_ns'].items() if k in connected}
    meva_aligned = None if not prefix else previous.get('aligned_meva')
    method = step['method']
    if method in {'manual','led'}:
        raise ValueError(f'{method.title()} synchronization is not implemented.')
    if method == 'imu':
        m = a if a['type']=='MEVA' else b
        n = a if a['type']=='NEON' else b
        progress('Estimating the IMU offset')
        report, neon_start, raw = estimate_imu(within(sourcecap,m['path']), within(sourcecap,n['path']), step['signals'])
        lag_ns = report['lag_samples']*10_000_000
        if index == 0:
            origins = {n['id']:str(neon_start),m['id']:str(neon_start-lag_ns)} if a['type']=='NEON' else {m['id']:'0', n['id']:str(lag_ns)}
        else:
            origins[b['id']] = str(int(origins[a['id']]) + (-lag_ns if a['type']=='NEON' else lag_ns))
        aligned = output/('sync_all_'+Path(m['path']).stem+'.csv')
        write_aligned_meva(aligned,raw,int(origins[m['id']]))
        meva_aligned = aligned.relative_to(cap).as_posix()
        offset = (int(origins[b['id']])-int(origins[a['id']]))/1e9
        result = dict(offset_seconds=offset, report=report, meva=m['id'], neon=n['id'])
    else:
        if a['type'] != 'MEVA':
            raise ValueError('Use synchronized MEVA as the MP reference.')
        if not meva_aligned:
            # MEVA can be the first, native time reference without an IMU pair.
            origins.setdefault(a['id'],'0')
            raw = meva_csv(within(sourcecap,a['path']))
            aligned = output/('sync_all_'+Path(a['path']).stem+'.csv')
            write_aligned_meva(aligned,raw,int(origins[a['id']]))
            meva_aligned = aligned.relative_to(cap).as_posix()
        diagnostics = sourcecap/'preprocessing/diagnostics'
        registry = diagnostics/'external_sources.json'
        known = read(registry) if registry.is_file() else {}
        label = 'exo'+str(known[b['path']]) if b['path'] in known else 'camera_'+hashlib.sha256(b['id'].encode()).hexdigest()[:12]
        cache = diagnostics/label
        report, pose, converted = analyze_video(within(sourcecap,b['path']), within(cap,meva_aligned), cache, step['segments'], progress)
        offset = report['combined_offset_s']
        origins[b['id']] = str(int(origins[a['id']])+round(offset*1e9))
        result = dict(offset_seconds=offset, report=report, converted=converted.relative_to(sourcecap).as_posix(),
                      pose=(cache/'video_pose.csv').relative_to(sourcecap).as_posix(), source=b['path'])
    current = dict(configuration(step), result=result)
    pairs = prefix+[current]+[configuration(s) for s in plan[index+1:]]
    return dict(schema_version=1, root=plan[0]['reference'], time_reference='UTC' if lookup[plan[0]['reference']]['type']=='NEON' else 'MEVA elapsed',
                pairs=pairs,origins_ns=origins,aligned_meva=meva_aligned,source_signature=signature(cap,entries))


def start(cap_id, plan, index):
    from . import jobs
    cap = capsule_path(cap_id)
    validate_plan(plan,devices(cap),index)
    if not 0 <= index < len(plan):
        raise ValueError('Invalid pair index.')
    resources = {cap.name,owner(cap).name,owner(cap,'preprocessing_reference').name}
    ident = uuid.uuid4().hex
    previous = load_state(cap)
    with jobs.LOCK:
        if any(key in jobs.ACTIVE for key in resources):
            raise ValueError('This Capsule or its shared sources are busy.')
        for key in resources:
            jobs.ACTIVE[key]=ident
        jobs.JOBS[ident]=dict(id=ident,capsule_id=cap_id,kind='pair',status='queued',message='Queued')
    def run():
        stage = workspace_root()/'runtime/multimodal'/ident
        stage.mkdir(parents=True,exist_ok=True)
        def update(**values):
            with jobs.LOCK:
                jobs.JOBS[ident].update(values)
                snapshot=dict(jobs.JOBS[ident])
            atomic_json(stage/'job.json',snapshot)
        try:
            update(status='running')
            output=cap/'preprocessing/synchronization'/ident
            output.mkdir(parents=True)
            state=execute_pair(cap,plan,index,previous,output,lambda msg:update(message=msg))
            atomic_json(state_path(cap),state)
            update(status='complete',message='Pair synchronized. Existing Capsule output is unchanged.')
        except Exception as error:
            update(status='failed',message=str(error))
        finally:
            with jobs.LOCK:
                for key in resources:
                    if jobs.ACTIVE.get(key)==ident:
                        jobs.ACTIVE.pop(key,None)
    threading.Thread(target=run,daemon=True).start()
    return dict(jobs.JOBS[ident])


def prepared_context(cap):
    """Resolve completed pair results; never rerun hidden auto-sync on export."""
    from .pipeline import inspect_inputs
    state=load_state(cap)
    if not state or any(not p.get('result') for p in state['pairs']):
        raise ValueError('Complete all synchronization pairs first.')
    lookup=validate_plan(state['pairs'],devices(cap))
    imu=[p for p in state['pairs'] if p['method']=='imu']
    if len(imu)!=1:
        raise ValueError('Capsule generation currently requires one MEVA/NEON IMU pair.')
    result=imu[0]['result'];m,n=lookup[result['meva']],lookup[result['neon']]
    sourcecap=owner(cap);meva=within(sourcecap,m['path']);neon=within(sourcecap,n['path'])
    x=inspect_inputs(meva,neon,sync=result['report'])
    shift=int(state['origins_ns'][n['id']])-int(x['it'][0])
    for name in ('it','gt','vt','mt'):
        x[name]=x[name]+shift
    x['start_ns']+=shift;x['end_ns']+=shift
    externals=[]
    for p in state['pairs']:
        if p['method']!='mp':
            continue
        d=lookup[p['target']];r=p['result'];pose=pd.read_csv(within(sourcecap,r['pose']))
        vt=int(state['origins_ns'][d['id']])+np.rint(pose.video_time_s.to_numpy()*1e9).astype(np.int64)
        if np.any(np.diff(vt)<=0):
            raise ValueError('External video timestamps must increase.')
        index=len(externals)
        from .preparation import identifier
        externals.append(dict(name=identifier(d['name'])+f'_exo{index}',source=d['path'],converted=within(sourcecap,r['converted']),vt=vt,synchronization=r['report'],index=index))
        x['start_ns']=max(x['start_ns'],int(vt[0]));x['end_ns']=min(x['end_ns'],int(vt[-1]))
    if x['end_ns']<=x['start_ns']:
        raise ValueError('The selected devices have no common time range.')
    return meva,neon,dict(sampling_rate_hz=100,header_row_1based=8),x,externals
