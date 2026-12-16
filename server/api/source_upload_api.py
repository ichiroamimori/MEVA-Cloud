"""Thin upload adapter. NEON conversion is called only after transfer/validation."""
import hashlib,json,re,uuid,threading
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import PurePosixPath
from typing import Literal
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,Field
from server.api.capsule_api import next_capsule_id,capsules_root,UPLOAD_LOCK,validate_filename
from server.retarget_config_store import workspace_root
from server.multimodal.storage import capsule_path,read,atomic_json,within
from server.multimodal.jobs import ACTIVE,LOCK

router=APIRouter(prefix='/api/sources');TRANSFER_LOCK=threading.Lock();INFLIGHT=set()
class CapsuleCreate(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    note:str=Field(default='',max_length=2000)
class FileSpec(BaseModel):
    path:str=Field(min_length=1,max_length=1000)
    size:int=Field(ge=0,le=100_000_000_000)
class SourceStart(BaseModel):
    capsule_id:str
    type:Literal['MEVA','NEON','VIDEO']
    note:str=Field(default='',max_length=2000)
    files:list[FileSpec]=Field(min_length=1,max_length=10000)

def relative(value):
    if '\\' in value or value.startswith('/') or any(p in ('','.','..') for p in value.split('/')):raise HTTPException(400,'Invalid relative path')
    for part in value.split('/'):validate_filename(part)
    return value

def session(ident):
    if not re.fullmatch('[0-9a-f]{32}',ident):raise HTTPException(404,'Upload not found')
    root=workspace_root()/'runtime/source_uploads'/ident
    if not (root/'manifest.json').exists():raise HTTPException(404,'Upload not found')
    return root,read(root/'manifest.json')

@router.post('/capsules')
def create(payload:CapsuleCreate):
    title=payload.title.strip()
    if not title:raise HTTPException(400,'CAPSULE NAMEを入力してください')
    with UPLOAD_LOCK:
        now=datetime.now(ZoneInfo('Asia/Tokyo'));ident=next_capsule_id(now);cap=capsules_root()/ident
        cap.mkdir(parents=True,exist_ok=False)
        atomic_json(cap/'metadata.json',dict(schema_version='2.0',capsule_id=ident,title=title,note=payload.note,created_at=now.isoformat(),modalities=[],sources=[],files=[],preparation_status='empty'))
        atomic_json(cap/'sources/source.json',dict(schema_version=1,sources={}))
    return {'id':ident}

@router.get('/capsules/{capsule_id}')
def details(capsule_id:str):
    try:
        from server.capsule_data import inventory, target_robot
        cap = capsule_path(capsule_id)
        result = inventory(cap)
        if not result["target_robot"]:
            result["target_robot"] = target_robot(cap)
        return result
    except (ValueError,FileNotFoundError,KeyError) as e:raise HTTPException(400,str(e)) from e

@router.get('/capsules/{capsule_id}/streams')
def streams(capsule_id:str):
    try:
        from server.source_streams import source_streams
        return source_streams(capsule_path(capsule_id))
    except (ValueError,FileNotFoundError,KeyError) as e:raise HTTPException(400,str(e)) from e

@router.post('/capsules/{capsule_id}/duplicate')
def duplicate(capsule_id:str,payload:CapsuleCreate):
    from copy import deepcopy
    from server.capsule_data import owner
    try:
        cap=capsule_path(capsule_id)
        if not payload.title.strip():raise ValueError('CAPSULE NAMEを入力してください')
        with LOCK,UPLOAD_LOCK:
            sourcecap=owner(cap)
            if cap.name in ACTIVE or sourcecap.name in ACTIVE:raise ValueError('処理中のCAPSULEは複製できません')
            now=datetime.now(ZoneInfo('Asia/Tokyo'));ident=next_capsule_id(now);dest=capsules_root()/ident
            original=read(cap/'metadata.json')
            value={k:deepcopy(original[k]) for k in ('schema_version','modalities','sources','meva_source') if k in original}
            preowner=owner(cap,'preprocessing_reference')
            value.update(schema_version='2.0',capsule_id=ident,title=payload.title.strip(),note=payload.note,created_at=now.isoformat(),preparation_status='synchronization_pending' if original.get('sources') else 'empty',cloned_from=cap.name,source_reference={'owner_capsule_id':sourcecap.name},preprocessing_reference={'owner_capsule_id':preowner.name,'directory':'preprocessing'})
            # New metadata only. No source/video copies, retarget results or output timeline.
            dest.mkdir(parents=True,exist_ok=False);atomic_json(dest/'metadata.json',value)
        return {'id':ident}
    except (ValueError,FileNotFoundError) as e:raise HTTPException(400,str(e)) from e

@router.post('/uploads')
def start(payload:SourceStart):
    try:cap=capsule_path(payload.capsule_id)
    except ValueError as e:raise HTTPException(400,str(e))
    from server.capsule_data import dependents
    if dependents(cap):raise HTTPException(409,'複製CAPSULEが参照しているソースには追加できません。新しいCAPSULEを作成してください')
    if read(cap/'metadata.json').get('source_reference'):raise HTTPException(409,'複製CAPSULEの共有ソースには追加できません。元のCAPSULEで追加してください')
    paths=[relative(f.path) for f in payload.files]
    # Strip one common dropped folder; preserve all nested file relationships.
    roots={p.split('/')[0] for p in paths}
    if len(roots)==1 and all('/' in p for p in paths):paths=[p.split('/',1)[1] for p in paths]
    if len({p.casefold() for p in paths})!=len(paths):raise HTTPException(400,'同名ファイルが重複しています')
    if 'source.json' in [p.casefold() for p in paths]:raise HTTPException(400,'source.jsonはサーバが管理します')
    ident=uuid.uuid4().hex;directory=workspace_root()/'runtime/source_uploads'/ident;directory.mkdir(parents=True)
    value=payload.model_dump();value['files']=[dict(path=p,size=f.size) for p,f in zip(paths,payload.files)];value['received']={};value['status']='uploading'
    atomic_json(directory/'manifest.json',value)
    return {'id':ident}

@router.put('/uploads/{ident}/{index}')
async def upload(ident:str,index:int,request:Request):
    root,m=session(ident)
    if m['status']!='uploading' or not 0<=index<len(m['files']):raise HTTPException(409,'Invalid upload state')
    with TRANSFER_LOCK:
        if (ident,index) in INFLIGHT:raise HTTPException(409,'File already uploading')
        INFLIGHT.add((ident,index))
    target=root/f'{index}.part';size=0;digest=hashlib.sha256()
    try:
        with target.open('wb') as f:
            async for chunk in request.stream():
                size+=len(chunk)
                if size>m['files'][index]['size']:raise HTTPException(413,'Size exceeds declaration')
                f.write(chunk);digest.update(chunk)
        if size!=m['files'][index]['size']:raise HTTPException(400,'Incomplete file')
        with TRANSFER_LOCK:
            m=read(root/'manifest.json');m['received'][str(index)]={'size':size,'sha256':digest.hexdigest()};atomic_json(root/'manifest.json',m)
    finally:
        with TRANSFER_LOCK:INFLIGHT.discard((ident,index))
    return {'bytes':size}

@router.post('/uploads/{ident}/complete')
def complete(ident:str):
    root,m=session(ident);cap=capsule_path(m['capsule_id'])
    with TRANSFER_LOCK:
        m=read(root/'manifest.json')
        if m['status']=='complete':return {'source':m['source']}
        if m['status']!='uploading' or any(item[0]==ident for item in INFLIGHT) or len(m['received'])!=len(m['files']):raise HTTPException(409,'アップロード未完了です')
        m['status']='processing';atomic_json(root/'manifest.json',m)
    try:
        staging=root/'source';staging.mkdir()
        for i,spec in enumerate(m['files']):
            part=root/f'{i}.part'
            if not part.is_file() or part.stat().st_size!=spec['size']:raise ValueError('Uploaded file missing')
            dest=within(staging,spec['path']);dest.parent.mkdir(parents=True,exist_ok=True);part.replace(dest)
        meva=None
        if m['type']=='MEVA':
            files=list(staging.glob('*.csv'))
            if len(files)!=1:raise ValueError('MEVAは1つのCSVと関連ファイルを指定してください')
            meva=files[0];key='meva_'+meva.stem
            from server.multimodal.readers import meva_csv
            _,columns,data=meva_csv(meva)
            if 'HeadIMU_gyr_x' not in columns:raise ValueError('MEVA CSVの形式が異なります')
        elif m['type']=='NEON':
            if not (staging/'info.json').is_file():raise ValueError('NEONのinfo.jsonを含む収録一式を指定してください')
            info=read(staging/'info.json');key='neon_'+str(info['recording_id']);validate_filename(key)
            # Preserve supplied extracted CSVs; generate only when both are absent.
            gaze=(staging/'gaze.csv').exists();imu=(staging/'imu.csv').exists()
            if gaze!=imu:raise ValueError('gaze.csvとimu.csvは両方指定するか、両方省略してください')
            if not gaze:
                from server.neon.converter import export_neon
                export_neon(staging,staging)
            from server.multimodal.readers import sensor_csv
            sensor_csv(staging/'gaze.csv');sensor_csv(staging/'imu.csv')
        else:key='video_'+uuid.uuid4().hex[:12]
        validate_filename(key)
        with LOCK,UPLOAD_LOCK:
            if cap.name in ACTIVE:raise ValueError('同期処理中です。終了後に追加してください')
            from server.capsule_data import dependents
            if dependents(cap) or read(cap/'metadata.json').get('source_reference'):raise ValueError('共有参照中のソースには追加できません')
            metadata=read(cap/'metadata.json');manifest=read(cap/'sources/source.json')
            if key in manifest['sources'] or (cap/'sources'/key).exists():raise ValueError('同じソースが登録済みです。上書きは行いません')
            if meva and metadata.get('meva_source'):raise ValueError('デモでは1CAPSULEにMEVA収録は1件です')
            if m['type']=='NEON' and any(v['type']=='NEON' for v in manifest['sources'].values()):raise ValueError('デモでは1CAPSULEにNEON収録は1件です')
            dest=cap/'sources'/key;staging.replace(dest)
            manifest['sources'][key]={'type':m['type'],'note':m['note']};atomic_json(cap/'sources/source.json',manifest)
            metadata.setdefault('sources',[]).append({'id':key,'type':m['type'].lower(),'directory':'sources/'+key,'storage':'server'})
            metadata['modalities']=sorted(set(metadata.get('modalities',[]))|{m['type']})
            if meva:metadata['meva_source']={'type':'meva','format':'csv','file':f'sources/{key}/{meva.name}','sampling_rate_hz':100,'header_row_1based':8}
            metadata['preparation_status']='synchronization_pending';atomic_json(cap/'metadata.json',metadata)
            published=cap/'capsule/capsule.json'
            if published.exists():
                value=read(published);value['preparation_status']='sources_changed';atomic_json(published,value)
        m.update(status='complete',source=key);atomic_json(root/'manifest.json',m);return {'source':key}
    except Exception as e:
        m.update(status='failed',error=str(e));atomic_json(root/'manifest.json',m);raise HTTPException(400,str(e)) from e
