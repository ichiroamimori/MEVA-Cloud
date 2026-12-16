"""Pose/IMU automatic external sync, reused from mp_test; no HTTP dependency."""
import json,os,hashlib,shutil
from pathlib import Path
from urllib.request import urlretrieve
import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter1d
from . import pose_features as core
from .storage import read,atomic_json
from .video import probe

def estimate(pose,meva,width,height):
    tv=pose.video_time_s.to_numpy();tm=meva.Timestamp.to_numpy().copy();tm-=tm[0];dt=np.median(np.diff(tv));lags=np.round(np.arange(-7,7.001,.01),2)
    signals={};diagnostics=[]
    def speed(values,valid,angular=False):
     values=np.asarray(values);valid=valid&np.isfinite(values).all(axis=1) if values.ndim==2 else valid&np.isfinite(values)
     result=np.full(len(tv),np.nan)
     indices=np.flatnonzero(valid)
     for segment in np.split(indices,np.flatnonzero(np.diff(indices)>1)+1):
      if len(segment)<7:continue
      x=values[segment]
      if angular:x=np.unwrap(x)
      v=np.gradient(gaussian_filter1d(x,2,axis=0),dt,axis=0)
      result[segment]=gaussian_filter1d(np.linalg.norm(v,axis=1) if x.ndim==2 else np.abs(v),2)
     return result
    def gyro(names):return gaussian_filter1d(core.gyro_magnitude(meva,names),12)
    def xy(name):return pose[[name+'_x',name+'_y']].to_numpy()*[width,height]
    def visible(names):return np.logical_and.reduce([pose[n+'_visibility'].to_numpy()>=.5 for n in names])&pose.pose_found.to_numpy().astype(bool)
    trunk=speed(np.deg2rad(pose.trunk_lean_2d_deg.to_numpy()),visible(['left_shoulder','right_shoulder','left_hip','right_hip']));signals['trunk']=(trunk,gyro(['Thoracic2','LumbarSpine','Pelvis']))
    for side in ['left','right']:
     title=side.title();sh=xy(side+'_shoulder');el=xy(side+'_elbow');wr=xy(side+'_wrist')
     elbow_names=[side+'_'+n for n in ['shoulder','elbow','wrist']]
     elbow_valid=visible(elbow_names)
     upper_valid=visible([side+'_shoulder',side+'_elbow'])
     hip=(xy('left_hip')+xy('right_hip'))/2
     wrist_valid=visible([side+'_wrist','left_hip','right_hip'])
     rows=[(side+'_elbow',speed(np.deg2rad(pose[side+'_elbow_angle_2d_deg'].to_numpy()),elbow_valid),gyro([title+'Forearm']),elbow_valid),
           (side+'_upper_arm',speed(np.arctan2((el-sh)[:,1],(el-sh)[:,0]),upper_valid,True),gyro([title+'UpperArm']),upper_valid),
           (side+'_wrist',speed((wr-hip)/height,wrist_valid),gyro([title+'Forearm',title+'Hand']),wrist_valid)]
     for name,v,m,valid in rows:
      coverage=float(np.isfinite(v).mean());accepted=coverage>=.30
      diagnostics.append(dict(name=name,usable_fraction=coverage,accepted=accepted,reason='usable coverage >=30%' if accepted else 'low visibility / fragmented detections'))
      if accepted:signals[name]=(v,m)
    def scan(v,m,region=None):
     r=[];counts=[]
     for lag in lags:
      aligned=np.interp(tv+lag,tm,m,left=np.nan,right=np.nan);mask=np.isfinite(v)&np.isfinite(aligned)&(tv>=.5)
      if region is not None:mask&=region
      counts.append(int(mask.sum()))
      r.append(float(np.corrcoef(v[mask],aligned[mask])[0,1]) if mask.sum()>=80 and np.std(v[mask])>1e-9 and np.std(aligned[mask])>1e-9 else np.nan)
     return np.array(r),counts
    curves={};rows=[];summary=[]
    for name,(v,m) in signals.items():
     curve,counts=scan(v,m)
     if not np.isfinite(curve).any():continue
     curves[name]=curve;i=np.nanargmax(curve)
     halves=[]
     for region in [tv<(tv[0]+tv[-1])/2,tv>=(tv[0]+tv[-1])/2]:
      c,_=scan(v,m,region);j=np.nanargmax(c) if np.isfinite(c).any() else None;halves.append(None if j is None else dict(offset_s=float(lags[j]),r=float(c[j])))
     summary.append(dict(signal=name,offset_s=float(lags[i]),r=float(curve[i]),samples=counts[i],half_results=halves))
     rows.extend(dict(signal=name,offset_s=float(lag),r=float(r),samples=n) for lag,r,n in zip(lags,curve,counts))
    # Screen arm signals for independent support of the torso estimate before fusion.
    if 'trunk' not in curves:raise ValueError('外部動画の体幹に同期可能な動きがありません')
    torso=next(s for s in summary if s['signal']=='trunk')
    if torso['r']<.5 or abs(torso['offset_s'])>=6.9:raise ValueError('外部動画の体幹同期が不確かです')
    supported=[s['signal'] for s in summary[1:] if s['r']>=.4 and abs(s['offset_s']-torso['offset_s'])<=.3]
    stable=[s for s in summary[1:] if s['signal'] in supported and all(h is not None and abs(h['offset_s']-s['offset_s'])<=.3 for h in s['half_results'])]
    if not stable:raise ValueError('外部動画の腕の同期が前半・後半で一致しません')
    if not supported:raise ValueError('No independently estimated arm signal supports torso; do not claim multisignal sync')
    arm=np.nanmean([curves[n] for n in supported],axis=0)
    combined=(curves['trunk']+arm)/2;i=np.nanargmax(combined);offset=float(lags[i])
    report=dict(convention='t_meva = t_video + offset_s',coverage_threshold=.30,visibility_threshold=.5,signals=summary,visibility=diagnostics,supported_arm_signals=supported,combined_offset_s=offset,combined_score=float(combined[i]),fusion='50% torso, 50% mean supported arm correlations; dependent arm channels share one group weight',warning='Agreement-gated fusion is exploratory and not independent accuracy proof; no clock drift or frame-accuracy claim')
    
    report['pose_frames']=len(pose);report['pose_detection_fraction']=float(pose.pose_found.mean());report['method_version']=2
    return report,rows

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def model_path():
    from server.retarget_config_store import workspace_root
    explicit=os.environ.get('MEVA_POSE_MODEL_PATH')
    target=Path(explicit) if explicit else workspace_root()/'runtime/models/pose_landmarker_full.task'
    if not target.is_file():
        if explicit:raise ValueError('指定されたMediaPipeモデルがありません')
        target.parent.mkdir(parents=True,exist_ok=True)
        import uuid
        temp=target.with_suffix('.'+uuid.uuid4().hex+'.tmp')
        urlretrieve(core.MODEL_URL,temp);temp.replace(target)
    return target

def analyze(video,meva,cache,progress=lambda message:None):
    cache=Path(cache);cache.mkdir(parents=True,exist_ok=True);model=model_path()
    info=probe(video);stream=next(s for s in info['streams'] if s['codec_type']=='video')
    signature=dict(video_sha256=digest(video),meva_sha256=digest(meva),model_sha256=digest(model),version=1,scale=.5)
    stamp=cache/'signature.json';matched=stamp.exists() and read(stamp)==signature
    if matched and (cache/'sync_result.json').exists() and read(cache/'sync_result.json').get('method_version')==2:return read(cache/'sync_result.json'),pd.read_csv(cache/'video_pose.csv')
    if matched and (cache/'video_pose.csv').exists():pose=pd.read_csv(cache/'video_pose.csv')
    else:
        progress('MediaPipeで外部動画の全フレームを解析')
        pose=core.extract(Path(video),model,cache,False,.5)
        atomic_json(stamp,signature)
    progress('外部動画の体幹・腕とMEVA IMUを照合')
    report,rows=estimate(pose,pd.read_csv(meva,skiprows=7),stream['width'],stream['height'])
    pd.DataFrame(rows).to_csv(cache/'offset_scan.csv',index=False)
    atomic_json(cache/'sync_result.json',report)
    return report,pose
