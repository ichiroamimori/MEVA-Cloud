"""Filesystem adapter for sync preparation. Outputs stay isolated until successful completion."""
import csv,json
from pathlib import Path
import numpy as np
from .readers import sensor_csv,meva_csv,write_csv
from .resampling import grid,interpolate,nearest_indices,quaternion_resample
from .synchronization import estimate_offset
from .video import scene_to_grid

def inspect_inputs(meva,neon,source_hz=100,header_row=8,*,sync=None):
    if float(source_hz)!=100:raise ValueError('同期推定は現段階ではMEVA 100 Hz入力に対応しています')
    pre,columns,data=meva_csv(meva,header_row)
    gyro=data[:,[columns.index('HeadIMU_gyr_'+axis) for axis in 'xyz']]
    ih,it,iv=sensor_csv(Path(neon)/'imu.csv');gh,gt,gv=sensor_csv(Path(neon)/'gaze.csv')
    regular=grid(it[0],it[-1],100);resampled,valid=interpolate(it,iv,regular)
    sync=sync if sync is not None else estimate_offset(np.nan_to_num(resampled[:,:3]),np.rad2deg(gyro),valid)
    mt=int(it[0])+(np.arange(len(data),dtype=np.int64)-sync['lag_samples'])*10_000_000
    videos=list(Path(neon).glob('*Scene*.mp4'))
    if len(videos)!=1:raise ValueError('デモではScene動画1本のNEON収録を指定してください')
    video=videos[0];vt=np.fromfile(video.with_suffix('.time'),dtype='<i8')
    if len(vt)<2 or np.any(np.diff(vt)<=0):raise ValueError('Invalid video .time')
    start=max(int(mt[0]),int(vt[0]),int(gt[0]),int(it[0]));end=min(int(mt[-1]),int(vt[-1]),int(gt[-1]),int(it[-1]))
    if end<=start:raise ValueError('No overlapping time range')
    return dict(sync=sync,start_ns=start,end_ns=end,pre=pre,columns=columns,meva=data,mt=mt,
                it=it,iv=iv,ih=ih,gt=gt,gv=gv,gh=gh,vt=vt,video=video)

def prepare(meva,neon,output,prefix,*,fps=30,start_seconds=0,end_seconds=None,source_hz=100,header_row=8,progress=lambda s:None,context=None,emit_imu=True):
    progress('100 Hz IMUで時刻差を推定');x=context if context is not None else inspect_inputs(meva,neon,source_hz,header_row)
    duration=(x['end_ns']-x['start_ns'])/1e9
    end_seconds=duration if end_seconds is None else float(end_seconds)
    if not 0<=start_seconds<end_seconds<=duration+1e-9:raise ValueError(f'切り出し範囲は0〜{duration:.6f}秒で指定してください')
    times=grid(x['start_ns']+round(start_seconds*1e9),x['start_ns']+round(end_seconds*1e9),fps)
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    indices=nearest_indices(x['vt'],times)
    video_name=prefix+'_neon.mp4'
    info=scene_to_grid(x['video'],output/video_name,indices,fps,len(x['vt']),progress)
    pts=info.pop('source_pts')
    pts_error=None
    if all(t is not None for t in pts):pts_error=float(np.max(np.abs((x['vt']-x['vt'][0])/1e9-(np.array(pts)-pts[0]))))
    gaze,gv=interpolate(x['gt'],x['gv'],times);imu,iv=interpolate(x['it'],x['iv'],times)
    write_csv(output/(prefix+'_gaze.csv'),x['gh'],times,gaze,gv)
    if emit_imu:write_csv(output/(prefix+'_imu.csv'),x['ih'],times,imu,iv)
    progress('MEVAを共通時間軸へ変換')
    motion=sample_meva(x,times,output/(prefix+'_meva.csv'))
    sf=(times-x['mt'][0])/10_000_000
    with (output/(prefix+'_frames.csv')).open('x',encoding='utf-8',newline='') as f:
        writer=csv.writer(f);writer.writerow(['frame','timestamp [ns]','video_source_frame','video_source_timestamp [ns]','video_error_ns','meva_source_frame','gaze_valid','imu_valid'])
        for i,t in enumerate(times):writer.writerow([i,str(int(t)),int(indices[i]),str(int(x['vt'][indices[i]])),int(x['vt'][indices[i]]-t),float(sf[i]),int(gv[i]),int(iv[i])])
    # Small browser data: skeleton points from existing MEVA column conventions.
    from server.retarget.viewer_data import MEVA_JOINTS,MEVA_SEGMENTS
    points=[];names=[]
    for name in MEVA_JOINTS+MEVA_SEGMENTS:
        if name in names:continue
        cols=[x['columns'].index(name+'_g_'+a) for a in 'xyz']
        points.append(motion[:,cols]);names.append(name)
    browser=dict(gaze=[row.tolist() if ok else None for row,ok in zip(gaze,gv)],meva_source_frame=sf.tolist(),
                 meva=dict(names=names,points=np.stack(points,axis=1).tolist()))
    browser_name=prefix+'_display.json';(output/browser_name).write_text(json.dumps(browser,allow_nan=False),encoding='utf-8')
    return dict(schema_version=1,timeline=dict(start_utc_ns=str(int(times[0])),end_utc_ns=str(int(times[-1])),sampling_rate_hz=float(fps),frame_count=len(times),duration_seconds=len(times)/float(fps)),
                synchronization=x['sync'],default_overlap=dict(start_utc_ns=str(x['start_ns']),end_utc_ns=str(x['end_ns']),duration_seconds=duration),
                files=dict(video=video_name,gaze=prefix+'_gaze.csv',imu=prefix+'_imu.csv',meva=prefix+'_meva.csv',frames=prefix+'_frames.csv',display=browser_name),
                video=dict(**info,pts_vs_time_max_error_seconds=pts_error,max_selection_error_ns=int(np.max(np.abs(x['vt'][indices]-times)))),
                source_meva=str(Path(meva).name),source_neon=Path(neon).name,
                interpolation=dict(method='CubicSpline; MEVA quaternion SLERP',max_gap_ns=50_000_000,no_extrapolation=True),
                note='Original source files unchanged; external video is not synchronized')

def sample_meva(x,times,path):
    motion,mvalid=interpolate(x['mt'],x['meva'],times)
    if not mvalid.all():raise ValueError('MEVA does not cover output range')
    # Quaternion components must be SLERP, never component-wise cubic splines.
    for j,name in enumerate(x['columns']):
        if name.endswith('_w') and '_q_' in name:
            base=name[:-1];cols=[x['columns'].index(base+a) for a in 'wxyz']
            motion[:,cols]=quaternion_resample(x['mt'],x['meva'][:,cols],times)
    motion[:,0]=0 # UTC written as integers below, never through a float array.
    with (Path(path)).open('x',encoding='utf-8',newline='') as f:
        writer=csv.writer(f);writer.writerows(x['pre']);writer.writerow(['timestamp [ns]']+x['columns'][1:])
        for t,row in zip(times,motion):writer.writerow([str(int(t))]+row[1:].tolist())
    return motion
