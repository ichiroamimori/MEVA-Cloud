"""Full-range preprocessing and selected-range distribution. No HTTP dependency."""
from pathlib import Path
import re,shutil,csv
import numpy as np
from .storage import inputs,read,atomic_json,within
from .pipeline import inspect_inputs,prepare,sample_meva
from .resampling import grid,interpolate,nearest_indices
from .readers import write_csv
from .video import scene_to_grid,external_to_mp4
from .external_sync import analyze,digest

def identifier(value):
    value=re.sub(r'\s+','_',str(value))
    value=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',value).strip(' .')
    if not value or value in {'.','..'}:raise ValueError('Invalid source identifier')
    return value

def context(cap,progress=lambda s:None,*,pair_plan=False):
    if pair_plan:
        from .pair_sync import prepared_context
        return prepared_context(cap)
    meva,neon,source=inputs(cap)
    x=inspect_inputs(meva,neon,source.get('sampling_rate_hz',100),source.get('header_row_1based',8))
    from server.capsule_data import owner
    sourcecap=owner(cap);cachecap=sourcecap
    diag=cachecap/'preprocessing/diagnostics';diag.mkdir(parents=True,exist_ok=True)
    registry=diag/'external_sources.json';indices=read(registry) if registry.exists() else {}
    externals=[];manifest=read(sourcecap/'sources/source.json')
    for key,spec in manifest['sources'].items():
        if spec['type']!='VIDEO':continue
        for video in sorted(within(sourcecap/'sources',key).rglob('*')):
            if video.suffix.lower() not in {'.mp4','.mts','.m2ts','.mov'}:continue
            relative=video.relative_to(sourcecap).as_posix()
            if relative not in indices:indices[relative]=max(indices.values(),default=-1)+1;atomic_json(registry,indices)
            index=indices[relative];name=identifier(video.stem)+f'_exo{index}'
            cache=diag/f'exo{index}';cache.mkdir(exist_ok=True)
            converted=cache/'converted.mp4';signature=cache/'conversion.json';sha=digest(video)
            if not converted.exists() or not signature.exists() or read(signature).get('sha256')!=sha:
                progress('外部カメラをMP4へ変換')
                candidate=cache/'converted.next.mp4'
                if candidate.exists():candidate.replace(cache/'interrupted.mp4')
                external_to_mp4(video,candidate);candidate.replace(converted);atomic_json(signature,dict(sha256=sha))
            report,pose=analyze(converted,meva,cache,progress)
            offset=report['combined_offset_s'];tv=pose.video_time_s.to_numpy()
            vt=x['mt'][0]+np.rint((tv+offset)*1e9).astype(np.int64)
            if len(vt)<2 or np.any(np.diff(vt)<=0):raise ValueError('External PTS are invalid')
            x['start_ns']=max(x['start_ns'],int(vt[0]));x['end_ns']=min(x['end_ns'],int(vt[-1]))
            externals.append(dict(name=name,source=relative,converted=converted,vt=vt,synchronization=report,index=index))
    if x['end_ns']<=x['start_ns']:raise ValueError('外部動画を含む共通区間がありません')
    return meva,neon,source,x,externals

def generate(cap,output,options,progress=lambda s:None):
    options=dict(options);pair_plan=options.pop('pair_plan',False)
    meva,neon,source,x,externals=context(cap,progress,pair_plan=pair_plan)
    output=Path(output);distribution=output/'capsule';pre=output/'preprocessing';diag=pre/'diagnostics'
    distribution.mkdir(parents=True);diag.mkdir(parents=True)
    nid=identifier(neon.name.removeprefix('neon_'));mid=identifier(meva.stem);fps=options['fps']
    result=prepare(meva,neon,distribution,'sync_'+nid,context=x,emit_imu=False,progress=progress,**options)
    # Public names are source IDs, internal assets live with preprocessing diagnostics.
    def rename(key,target,where):
        original=distribution/result['files'][key];original.replace(where/target);result['files'][key]=target
    rename('video',f'sync_{nid}_ego.mp4',distribution)
    rename('meva',f'sync_{mid}.csv',distribution)
    result['files'].pop('imu',None)
    for key in ['frames','display']:rename(key,result['files'][key],diag)
    start=int(result['timeline']['start_utc_ns']);end=int(result['timeline']['end_utc_ns']);times=grid(start,end+1,fps)
    if len(times)!=result['timeline']['frame_count']:raise ValueError('Common frame grid mismatch')
    full=[]
    def record(name,kind,t):
        full.append(dict(file='preprocessing/'+name,type=kind,start_utc_ns=str(int(t[0])),end_utc_ns=str(int(t[-1])),sampling_rate_hz=float(fps),frame_count=len(t)))
    preowner=owner(cap,'preprocessing_reference');previous=read(preowner/'capsule/capsule.json') if (preowner/'capsule/capsule.json').is_file() else {}
    shared=previous.get('preprocessing',{}).get('files',[])
    reuse=not pair_plan and preowner!=cap and bool(shared) and all(float(f.get('sampling_rate_hz',0))==float(fps) and within(preowner,f['file']).is_file() for f in shared)
    if reuse:full.extend(shared)
    else:
        for kind,ts,vals,head in [('imu',x['it'],x['iv'],x['ih']),('gaze',x['gt'],x['gv'],x['gh'])]:
            t=grid(ts[0],ts[-1],fps);v,valid=interpolate(ts,vals,t);name=f'sync_all_{nid}_{kind}.csv'
            write_csv(pre/name,head,t,v,valid);record(name,kind,t)
        t=grid(x['mt'][0],x['mt'][-1],fps);name=f'sync_all_{mid}.csv';sample_meva(x,t,pre/name);record(name,'meva',t)
        t=grid(x['vt'][0],x['vt'][-1],fps);name=f'sync_all_{nid}_ego.mp4'
        scene_to_grid(x['video'],pre/name,nearest_indices(x['vt'],t),fps,len(x['vt']),progress);record(name,'ego',t)
    result['external_videos']=[]
    for e in externals:
        name='sync_'+e['name']+'.mp4';indices=nearest_indices(e['vt'],times)
        scene_to_grid(e['converted'],distribution/name,indices,fps,len(e['vt']),progress)
        mapping='sync_'+e['name']+'_frames.csv'
        with (diag/mapping).open('x',encoding='utf-8',newline='') as f:
            writer=csv.writer(f);writer.writerow(['frame','timestamp [ns]','source_frame','source_timestamp [ns]','selection_error_ns'])
            for i,timestamp in enumerate(times):writer.writerow([i,str(int(timestamp)),int(indices[i]),str(int(e['vt'][indices[i]])),int(e['vt'][indices[i]]-timestamp)])
        result['external_videos'].append(dict(file=name,source=e['source'],index=e['index'],synchronized=True,duration_seconds=len(times)/fps,source_start_utc_ns=str(int(e['vt'][0])),frame_mapping='preprocessing/diagnostics/'+mapping,synchronization=e['synchronization']))
        if not reuse:
            t=grid(e['vt'][0],e['vt'][-1],fps);name='sync_all_'+e['name']+'.mp4'
            scene_to_grid(e['converted'],pre/name,nearest_indices(e['vt'],t),fps,len(e['vt']),progress);record(name,'exo',t)
        atomic_json(diag/f'exo{e["index"]}_synchronization.json',e['synchronization'])
    result.update(schema_version=2,time_reference='UTC',preprocessing=dict(owner_capsule_id=preowner.name if reuse else cap.name,directory='preprocessing',files=full),note='Constant-offset NEON/MEVA/external synchronization; no clock drift correction')
    if pair_plan:
        from .pair_sync import load_state
        state=load_state(cap)
        result['time_reference']=state['time_reference']
        result['synchronization_pairs']=state['pairs']
        result['timeline']['time_reference']=state['time_reference']
    result['asset_locations']={name:('preprocessing/diagnostics/' if key in ['frames','display'] else 'capsule/')+name for key,name in result['files'].items()}
    result['asset_locations'].update({v['file']:'capsule/'+v['file'] for v in result['external_videos']})
    # FFmpeg logs are diagnostic files, including those written beside public MP4s.
    for log in output.rglob('*.ffmpeg.log'):
        if log.parent!=diag:log.replace(diag/log.name)
    return result
