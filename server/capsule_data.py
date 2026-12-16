"""Capsule inventory, shared-source resolution and fixed output conditions.

No HTTP or algorithm dependencies. Source references are whole-Capsule references,
validated within the current user's capsules; no arbitrary external paths.
"""
import json,re
from pathlib import Path
from threading import Lock

TARGET_ROBOT_LOCK = Lock()
TARGET_ROBOT_FIXED_MESSAGE = 'TARGET ROBOTは確定済みです。変更するにはCAPSULEを複製してください。'


def target_robot(cap):
    cap = Path(cap)
    path = cap / 'metadata.json'
    if not path.is_file():
        return None
    fixed = read(path).get('target_robot')
    if fixed or not (cap / 'retarget').is_dir():
        return fixed
    from server.api.capsule_delivery_api import legacy_delivery_results
    return legacy_delivery_results(cap)[0]


def bind_target_robot(cap, variant):
    from server.api.capsule_api import UPLOAD_LOCK
    from server.multimodal.jobs import ACTIVE, LOCK
    from server.multimodal.storage import atomic_json

    path = Path(cap) / 'metadata.json'
    with TARGET_ROBOT_LOCK, LOCK, UPLOAD_LOCK:
        metadata = read(path)
        current = metadata.get('target_robot')
        require_target_robot(cap, variant.variant_id)
        if not current:
            if Path(cap).name in ACTIVE:
                raise ValueError('Wait for synchronization to finish before fixing the Target Robot.')
            current = {
                'manufacturer': variant.manufacturer_id,
                'model': variant.robot_id,
                'variant': variant.variant_id,
                'name': variant.robot_name,
                'variant_name': variant.public_dict()['short_name'],
            }
            metadata['target_robot'] = current
            atomic_json(path, metadata)
        return current


def require_target_robot(cap, variant):
    fixed = target_robot(cap)
    if fixed and fixed['variant'] != variant:
        raise ValueError(TARGET_ROBOT_FIXED_MESSAGE)

def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))

def owner(cap,field='source_reference'):
    cap=Path(cap).resolve();root=cap.parent;seen=set()
    while True:
        if cap.name in seen:raise ValueError('Circular Capsule reference')
        seen.add(cap.name)
        ref=read(cap/'metadata.json').get(field) or {}
        ident=ref.get('owner_capsule_id')
        if not ident or ident==cap.name:return cap
        if not re.fullmatch(r'\d{10}',str(ident)):raise ValueError('Invalid Capsule reference')
        cap=(root/ident).resolve()
        if cap.parent!=root or not (cap/'metadata.json').is_file():raise ValueError('Referenced Capsule is unavailable')

def manifest(cap):
    path=Path(cap)/'capsule/capsule.json'
    return read(path) if path.is_file() else {}


def external_view_numbers(cap, source_paths):
    numbers = {}
    for index, video in enumerate(manifest(cap).get('external_videos', [])):
        source = video.get('source')
        if source:
            number = video.get('index')
            numbers[source] = (index if number is None else number) + 1
    next_number = max(numbers.values(), default=0) + 1
    for source in source_paths:
        if source not in numbers:
            numbers[source] = next_number
            next_number += 1
    return numbers

def synchronized(cap):
    m=manifest(cap);metadata=read(Path(cap)/'metadata.json')
    return bool(m.get('timeline')) and m.get('preparation_status')!='sources_changed' and metadata.get('preparation_status')=='synchronized'

def effective_meva(cap):
    cap=Path(cap);meta=read(cap/'metadata.json');source=dict(meta.get('meva_source') or {})
    if synchronized(cap):
        m=manifest(cap);name=m.get('files',{}).get('meva')
        if not name or Path(name).name!=name:raise ValueError('Invalid synchronized MEVA file')
        source.update(file='capsule/'+name,sampling_rate_hz=m['timeline']['sampling_rate_hz'],frame_count=m['timeline']['frame_count'],capsule_grid=True)
        return cap,source
    return owner(cap),source

def inventory(cap):
    cap=Path(cap);metadata=read(cap/'metadata.json');sourcecap=owner(cap);registry=sourcecap/'sources/source.json'
    sources=read(registry).get('sources',{}) if registry.is_file() else {}
    rows=[];ready=synchronized(cap)
    for key,value in sources.items():
        directory=(sourcecap/'sources'/key).resolve()
        if directory.parent!=(sourcecap/'sources').resolve():raise ValueError('Invalid source directory')
        kind=value.get('type','');name=key
        if kind=='MEVA':name=Path(metadata.get('meva_source',{}).get('file',key)).stem
        elif kind=='NEON':name=key.removeprefix('neon_')
        elif kind=='VIDEO':
            files=sorted(p.name for p in directory.rglob('*') if p.is_file() and p.suffix.lower() in {'.mp4','.mts','.m2ts','.mov'})
            name=' / '.join(files) or key
        rows.append(dict(id=key,type=kind,name=name,note=value.get('note',''),status='synchronized' if ready else 'pending'))
    if not rows and metadata.get('meva_source'):
        rows.append(dict(id='legacy_meva',type='MEVA',name=Path(metadata['meva_source'].get('file','')).stem,note='',status='ready'))
    # MEVA-only Capsules can retarget directly from the registered recording.
    source_file = (metadata.get('meva_source') or {}).get('file')
    legacy = False
    if source_file and not any(r['type'] in {'NEON', 'VIDEO'} for r in rows):
        motion_path = (sourcecap / source_file.replace('\\', '/')).resolve()
        legacy = motion_path.is_relative_to(sourcecap) and motion_path.is_file()
    if legacy:
        for row in rows:row['status']='ready'
    return dict(id=cap.name,title=metadata.get('title',cap.name),note=metadata.get('note',''),sources=rows,synchronized=ready,retarget_available=ready or legacy,timeline=manifest(cap).get('timeline') if ready else None,preparation_status=metadata.get('preparation_status','legacy'),source_owner=sourcecap.name,source_reference=metadata.get('source_reference'),legacy_meva=legacy,target_robot=metadata.get('target_robot'))

def require_run_rate(cap,config):
    if not synchronized(cap):return
    rate=float(manifest(cap)['timeline']['sampling_rate_hz'])
    requested=float(config.get('sampling',{}).get('rate_fps',rate))
    if abs(rate-requested)>1e-9:raise ValueError('Sampling rate is fixed by the Capsule. Duplicate it to use another rate.')

def dependents(cap):
    cap=Path(cap);result=[]
    for other in cap.parent.iterdir():
        if other==cap or not (other/'metadata.json').is_file():continue
        meta=read(other/'metadata.json')
        if any((meta.get(field) or {}).get('owner_capsule_id')==cap.name for field in ('source_reference','preprocessing_reference')):result.append(other.name)
    return result
