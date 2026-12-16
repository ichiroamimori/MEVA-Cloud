"""MEVA vs consumer video camera: MediaPipe Pose synchronization PoC.

Outputs video_pose.csv, synchronization.png and sync_result.json.
Use with recorded MOV/MP4 (constant nominal frame rate) and MEVA export CSV.

Example:
 python run_pose_sync.py --video external.mp4 --meva export.csv --download-model

Note: The actual uploaded video was NOT processed with MediaPipe in the
ChatGPT environment due to unavailable runtime package/network.
"""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
from urllib.request import urlretrieve

import cv2
import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter1d

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task"
)

# MediaPipe Pose landmark names (person's own left/right)
P = {
    "left_shoulder": 11, "right_shoulder": 12,
    "left_elbow": 13, "right_elbow": 14,
    "left_wrist": 15, "right_wrist": 16,
    "left_hip": 23, "right_hip": 24,
    "left_knee": 25, "right_knee": 26,
    "left_ankle": 27, "right_ankle": 28,
}
POSE_EDGES = [
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
    (11, 23), (12, 24), (23, 24), (23, 25), (25, 27),
    (24, 26), (26, 28),
]


def angle_deg(a, b, c):
    """Angle of ABC, using 2D projected landmarks."""
    if a is None or b is None or c is None:
        return np.nan
    u, v = a-b, c-b
    den = np.linalg.norm(u)*np.linalg.norm(v)
    if den < 1e-6:
        return np.nan
    return np.rad2deg(np.arccos(np.clip(float(np.dot(u, v)/den), -1, 1)))


def extract(video: Path, model: Path, out: Path, preview: bool, scale: float):
    import mediapipe as mp
    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model.resolve())),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or not (fps > 0):
        raise RuntimeError(f"Cannot open video: {video}")
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    outw, outh = max(1, round(w*scale)), max(1, round(h*scale))
    writer = None
    if preview:
        writer = cv2.VideoWriter(str(out/'pose_overlay.mp4'), cv2.VideoWriter_fourcc(*'mp4v'), fps, (outw, outh))
        if not writer.isOpened():
            raise RuntimeError('Unable to create preview MP4')
    rows, prevgray, n = [], None, 0
    try:
        with mp.tasks.vision.PoseLandmarker.create_from_options(options) as landmarker:
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                smaller = cv2.resize(frame, (outw, outh), interpolation=cv2.INTER_AREA)
                gray = cv2.cvtColor(smaller, cv2.COLOR_BGR2GRAY)
                # A separately useful global video motion proxy, not a pose estimate.
                motion = float(np.mean(cv2.absdiff(gray, prevgray))) if prevgray is not None else 0.0
                prevgray = gray
                pts=float(cap.get(cv2.CAP_PROP_POS_MSEC))/1000
                if n==0:first_pts=pts
                time_s=pts-first_pts
                if n and time_s<=rows[-1]['video_time_s']:raise ValueError('Video PTS must increase')
                timestamp_ms = round(1000*time_s)
                rgb = cv2.cvtColor(smaller, cv2.COLOR_BGR2RGB)
                rgb = np.ascontiguousarray(rgb)
                result = landmarker.detect_for_video(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), timestamp_ms)
                rec = {'video_time_s': time_s, 'frame_index': n, 'frame_motion': motion, 'pose_found': 0}
                if result.pose_landmarks:
                    rec['pose_found'] = 1
                    lm = result.pose_landmarks[0]
                    for idx, point in enumerate(lm):
                        for field in ('x','y','z','visibility','presence'):
                            rec[f'lm{idx}_{field}']=getattr(point,field)
                    for name, idx in P.items():
                        rec[name+'_x'] = lm[idx].x
                        rec[name+'_y'] = lm[idx].y
                        rec[name+'_visibility'] = lm[idx].visibility
                    xy = {}
                    for idx, point in enumerate(lm):
                        for field in ('x','y','z','visibility','presence'):
                            rec[f'lm{idx}_{field}']=getattr(point,field)
                    for name, idx in P.items():
                        xy[name] = np.array([lm[idx].x*outw, lm[idx].y*outh]) if lm[idx].visibility >= .35 else None
                    for side in ('left','right'):
                        rec[side+'_elbow_angle_2d_deg'] = angle_deg(
                            xy[side+'_shoulder'], xy[side+'_elbow'], xy[side+'_wrist'])
                        rec[side+'_knee_angle_2d_deg'] = angle_deg(
                            xy[side+'_hip'], xy[side+'_knee'], xy[side+'_ankle'])
                    shoulders = [xy['left_shoulder'], xy['right_shoulder']]
                    hips = [xy['left_hip'], xy['right_hip']]
                    if all(v is not None for v in shoulders+hips):
                        sh, hip = np.mean(shoulders,axis=0), np.mean(hips,axis=0)
                        # Positive tilt means shoulder to the right of hip in image coordinates.
                        rec['trunk_lean_2d_deg'] = np.rad2deg(np.arctan2(sh[0]-hip[0],hip[1]-sh[1]))
                    if writer:
                        for i,j in POSE_EDGES:
                            if min(lm[i].visibility,lm[j].visibility) < .35: continue
                            a = (int(lm[i].x*outw), int(lm[i].y*outh))
                            b = (int(lm[j].x*outw), int(lm[j].y*outh))
                            cv2.line(smaller,a,b,(0,220,255),2)
                        for idx in P.values():
                            if lm[idx].visibility >= .35:
                                cv2.circle(smaller,(int(lm[idx].x*outw),int(lm[idx].y*outh)),3,(0,100,255),-1)
                rows.append(rec)
                if writer:
                    writer.write(smaller)
                n += 1
                if n % 100 == 0: print(f'Processed {n} frames')
    finally:
        cap.release()
        if writer: writer.release()
    df = pd.DataFrame(rows)
    df.to_csv(out/'video_pose.csv',index=False,encoding='utf-8-sig')
    return df


def gyro_magnitude(meva, names):
    vals=[]
    for name in names:
        cols=[name+'IMU_gyr_'+axis for axis in 'xyz']
        if all(col in meva for col in cols):
            vals.append(np.linalg.norm(meva[cols].to_numpy(dtype=float),axis=1))
    if not vals:
        return None
    return np.nanmean(vals,axis=0)


def filtered_derivative(t, vals):
    y=np.asarray(vals,dtype=float)
    s=pd.Series(y).interpolate(limit=6,limit_direction='both').to_numpy()
    if np.isfinite(s).sum()<20: return None
    if np.any(~np.isfinite(s)):
        s=np.interp(t,t[np.isfinite(s)],s[np.isfinite(s)])
    dt=np.median(np.diff(t))
    return gaussian_filter1d(np.abs(np.gradient(gaussian_filter1d(s,2),dt)),2)


def scan_offset(tv, v, tm, m, max_offset=7.0):
    # Convention: MEVA time = video time + offset
    v=gaussian_filter1d(np.asarray(v,dtype=float),3)
    m=gaussian_filter1d(np.asarray(m,dtype=float),max(1,int(.12 / np.median(np.diff(tm)))))
    curves=[]
    for lag in np.arange(-max_offset, max_offset+0.0001, .01):
        mm=np.interp(tv+lag,tm,m,left=np.nan,right=np.nan)
        good=np.isfinite(v)&np.isfinite(mm)&(tv>=.5)
        if good.sum()<max(40,.35*len(tv)):
            curves.append((lag,np.nan));continue
        a,b=v[good],mm[good]
        if a.std()<1e-8 or b.std()<1e-8:
            curves.append((lag,np.nan));continue
        curves.append((lag,float(np.corrcoef(a,b)[0,1])))
    arr=np.asarray(curves)
    if not np.isfinite(arr[:,1]).any():
        return None,arr
    return tuple(map(float,arr[np.nanargmax(arr[:,1])])),arr

