from pathlib import Path
import re
import numpy as np
from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from typing import Literal
from server.multimodal.storage import capsule_path,read,within,inputs
from server.multimodal import jobs
from server.multimodal.preparation import context
from server.retarget.viewer_data import read_viewer_bin

router=APIRouter(prefix='/api/multimodal')
class PairSpec(BaseModel):
    reference:str=Field(min_length=1,max_length=500)
    target:str=Field(min_length=1,max_length=500)
    method:Literal["imu","mp","led","manual"]
    signals:list[Literal["gyro","acc"]]=Field(default_factory=list,max_length=2)
    segments:list[str]=Field(default_factory=list,max_length=3)

class PairRequest(BaseModel):
    pairs:list[PairSpec]=Field(min_length=1,max_length=32)
    index:int=Field(ge=0,le=31)

class PrepareRequest(BaseModel):
    pair_plan:bool=False
    fps:float=Field(default=30,ge=1,le=120,allow_inf_nan=False)
    start_seconds:float=Field(default=0,ge=0,allow_inf_nan=False)
    end_seconds:float|None=Field(default=None,gt=0,allow_inf_nan=False)

def guarded(fn):
    try:return fn()
    except (ValueError,FileNotFoundError,KeyError) as e:raise HTTPException(400,str(e)) from e

@router.get('/{capsule_id}/manifest')
def manifest(capsule_id:str):
    def load():
        cap=capsule_path(capsule_id);path=cap/'capsule/capsule.json'
        result=read(path) if path.exists() else {};result['title']=read(cap/'metadata.json').get('title',capsule_id)
        files = result.get('files', {})
        locations = result.get('asset_locations', {})

        def available(name):
            return bool(name and within(cap, locations.get(name, 'capsule/' + name)).is_file())

        for key in ('video', 'gaze', 'wrist_view_right', 'wrist_view_left'):
            if key in files and not available(files[key]):
                del files[key]
        if 'external_videos' in result:
            videos = []
            for index, video in enumerate(result['external_videos']):
                if available(video.get('file')):
                    videos.append({'index': index, **video})
            result['external_videos'] = videos
        return result
    return guarded(load)

@router.get('/{capsule_id}/inspect')
def inspect(capsule_id:str,pair_plan:bool=False):
    def inspect_one():
        cap=capsule_path(capsule_id);_,_,_,x,external=context(cap,pair_plan=pair_plan)
        return dict(start_utc_ns=str(x['start_ns']),end_utc_ns=str(x['end_ns']),duration_seconds=(x['end_ns']-x['start_ns'])/1e9,synchronization=x['sync'],external=[dict(source=e['source'],offset_s=e['synchronization']['combined_offset_s']) for e in external])
    return guarded(inspect_one)

@router.get('/{capsule_id}/pairs')
def pair_context(capsule_id:str):
    from server.multimodal.pair_sync import context_data
    return guarded(lambda:context_data(capsule_path(capsule_id)))

@router.post('/{capsule_id}/pairs')
def pair_start(capsule_id:str,request:PairRequest):
    from server.multimodal.pair_sync import start
    return guarded(lambda:start(capsule_id,[p.model_dump() for p in request.pairs],request.index))

@router.post('/{capsule_id}/prepare')
def prepare(capsule_id:str,request:PrepareRequest):return guarded(lambda:jobs.start(capsule_id,request.model_dump()))

@router.get('/jobs/{job_id}/status')
def job_status(job_id:str):return guarded(lambda:jobs.status(job_id))

@router.get('/{capsule_id}/file/{filename}')
def asset(capsule_id:str,filename:str):
    def serve():
        cap=capsule_path(capsule_id)
        active=jobs.ACTIVE.get(capsule_id)
        if active and jobs.JOBS.get(active,{}).get('status')=='publishing':raise HTTPException(409,'処理結果を保存中です')
        meta=read(cap/'capsule/capsule.json')
        allowed=set(meta.get('files',{}).values())|{x['file'] for x in meta.get('external_videos',[])}
        if filename not in allowed or Path(filename).name!=filename:raise ValueError('Unknown display asset')
        location=meta.get('asset_locations',{}).get(filename,'capsule/'+filename)
        if not location.startswith(('capsule/','preprocessing/diagnostics/')):raise ValueError('Invalid asset location')
        return FileResponse(within(cap,location),headers={'Cache-Control':'no-cache'})
    return guarded(serve)

def catalog(cap):
    root=Path(__file__).resolve().parents[2];robots=[]
    for maker,robot,variant in [('unitree','g1','g1_29dof'),('booster','k1','k1_22dof')]:
        definition=read(root/f'server/robots/{maker}/{robot}/manifest.json');directory=cap/'retarget'/variant;results=[]
        for stage in ['primary','main','post']:
            for binfile in sorted(directory.rglob(f'*_{stage}_viewer.bin')):
                key=binfile.relative_to(cap/'retarget').as_posix()
                results.append(dict(key=key,id=binfile.name.removesuffix(f'_{stage}_viewer.bin'),stage=stage.title()))
        robots.append(dict(id=variant,name=definition['robot']['name'],results=results))
    return robots

@router.get('/{capsule_id}/results')
def results(capsule_id:str):return guarded(lambda:catalog(capsule_path(capsule_id)))

@router.get('/{capsule_id}/motion')
def motion(capsule_id:str,key:str):
    def load():
        cap=capsule_path(capsule_id)
        if key not in {r['key'] for robot in catalog(cap) for r in robot['results']}:raise ValueError('Unknown result')
        meta,arrays=read_viewer_bin(within(cap/'retarget',key))
        source=arrays.get('source_frame_float',arrays.get('source_frame_nearest',arrays.get('source_frame')))
        if source is None or np.any(np.diff(source)<=0):raise ValueError('Result has no usable MEVA frame mapping')
        binpath=within(cap/'retarget',key)
        configpath=binpath.with_name(binpath.name.replace('_viewer.bin','_config.json'))
        motion_source=read(configpath).get('source',{}) if configpath.is_file() else {}
        if motion_source.get('capsule_grid'):
            m=read(cap/'capsule/capsule.json');displayname=m['files']['display']
            display=read(within(cap,m['asset_locations'][displayname]))
            mapping=np.asarray(display['meva_source_frame'],dtype=float)
            last=len(mapping)-1
            if np.any(source<0) or np.any(source>=len(mapping)) or (not motion_source.get('hold_last_sample') and np.any(source>last)):
                raise ValueError('Result is outside Capsule grid')
            # Time advances to the end of the final synchronized frame slot.
            # The pose itself holds the last observed sample in that slot.
            step=(mapping[-1]-mapping[-2]) if last else 0.0
            source=np.interp(source,np.arange(len(mapping)),mapping)+np.maximum(source-last,0)*step
        positions=arrays['link_pos'];parents=arrays['body_parent_index']
        edges=[[int(parent),i] for i,parent in enumerate(parents) if 0<=parent<len(parents)]
        # Share the same saved render geometry as Result Viewer. Keep legacy fields.
        render_keys = ('link_pos', 'link_quat', 'body_parent_index', 'foot_support_point_pos')
        viewer = dict(header=meta, arrays={name: arrays[name].reshape(-1).tolist()
                      for name in render_keys if name in arrays})
        return dict(source_frame=source.tolist(),points=positions.tolist(),edges=edges,names=meta['link_names'],source_fps=read(cap/'metadata.json')['meva_source'].get('sampling_rate_hz',100),viewer=viewer)
    return guarded(load)
