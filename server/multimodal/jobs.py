import threading,uuid,shutil
from pathlib import Path
from server.retarget_config_store import workspace_root
from .storage import capsule_path,read,atomic_json,inputs,within
from .preparation import generate
from .video import external_to_mp4

LOCK=threading.Lock();ACTIVE={};JOBS={}
def start(capsule_id,options):
    cap=capsule_path(capsule_id)
    from server.capsule_data import owner
    resources={cap.name,owner(cap).name,owner(cap,'preprocessing_reference').name}
    with LOCK:
        if any(key in ACTIVE for key in resources):raise ValueError('このCAPSULEまたは共有前処理は処理中です')
        manifest=cap/'capsule/capsule.json'
        if manifest.exists() and read(manifest).get('timeline'):
            previous=read(manifest)
            if previous.get('preparation_status')!='sources_changed':raise ValueError('同期済みCAPSULEです。条件を変更する場合は複製してください')
            if float(options['fps'])!=float(previous['timeline']['sampling_rate_hz']):
                raise ValueError('同期済みCAPSULEです。別レートの生成は複製先で行ってください')
        ident=uuid.uuid4().hex
        for key in resources:ACTIVE[key]=ident
        JOBS[ident]=dict(id=ident,capsule_id=capsule_id,status='queued',message='準備中')
    threading.Thread(target=run,args=(ident,cap,options),daemon=True).start()
    return dict(JOBS[ident])

def run(ident,cap,options):
    stage=workspace_root()/'runtime/multimodal'/ident;stage.mkdir(parents=True)
    def update(**values):
        with LOCK:JOBS[ident].update(values);value=dict(JOBS[ident])
        atomic_json(stage/'job.json',value)
    try:
        update(status='running')
        result=generate(cap,stage/'output',options,lambda message:update(message=message))
        from .publication import publish
        metadata=read(cap/'metadata.json')
        result.update(capsule_id=cap.name,title=metadata.get('title',cap.name),preparation_status='synchronized',processing_job_id=ident)
        update(status='publishing',message='処理結果を保存中')
        publish(cap,stage,result)
        update(status='complete',message='同期データ生成完了')
    except Exception as e:update(status='failed',message=str(e))
    finally:
        with LOCK:
            for key in [key for key,value in ACTIVE.items() if value==ident]:ACTIVE.pop(key,None)

def status(ident):
    if len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident):raise ValueError('Invalid job ID')
    with LOCK:
        if ident in JOBS:return dict(JOBS[ident])
    path=workspace_root()/'runtime/multimodal'/ident/'job.json'
    if not path.exists():raise ValueError('Job not found')
    value=read(path)
    if value['status'] in ('running','queued','publishing'):value.update(status='failed',message='サーバ再起動で処理が中断されました。再実行してください')
    return value
