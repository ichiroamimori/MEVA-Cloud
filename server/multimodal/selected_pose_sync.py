"""Selected anatomical signals for MP correlation; independent of HTTP/storage."""
import numpy as np
from scipy.ndimage import gaussian_filter1d
from .pose_features import gyro_magnitude

SEGMENTS = {
    'LeftUpperArm': ('left_shoulder', 'left_elbow'),
    'RightUpperArm': ('right_shoulder', 'right_elbow'),
    'LeftForearm': ('left_elbow', 'left_wrist'),
    'RightForearm': ('right_elbow', 'right_wrist'),
    'LeftUpperLeg': ('left_hip', 'left_knee'),
    'RightUpperLeg': ('right_hip', 'right_knee'),
    'LeftLowerLeg': ('left_knee', 'left_ankle'),
    'RightLowerLeg': ('right_knee', 'right_ankle'),
    'Spine': ('left_hip', 'right_hip', 'left_shoulder', 'right_shoulder'),
}


def validate_segments(segments):
    if not 1 <= len(segments) <= 3 or len(set(segments)) != len(segments) or any(s not in SEGMENTS for s in segments):
        raise ValueError('Choose one to three distinct MP segments.')


def estimate_selected(pose, meva, width, height, segments):
    validate_segments(segments)
    tv = pose.video_time_s.to_numpy(dtype=float)
    tm = meva.iloc[:, 0].to_numpy(dtype=float).copy()
    if '[ns]' in str(meva.columns[0]):
        tm = (meva.iloc[:, 0].to_numpy(dtype=np.int64) - int(meva.iloc[0, 0])) / 1e9
    else:
        tm -= tm[0]
    if len(tv) < 80 or np.any(np.diff(tv) <= 0) or np.any(np.diff(tm) <= 0):
        raise ValueError('MP synchronization requires increasing timestamps and at least 80 video frames.')
    lags = np.round(np.arange(-7, 7.001, .01), 2)
    curves, reports = [], []
    def xy(name):
        return pose[[name+'_x', name+'_y']].to_numpy(dtype=float) * [width, height]
    for name in segments:
        points = SEGMENTS[name]
        required = [point+suffix for point in points for suffix in ('_x','_y','_visibility')]
        if any(column not in pose for column in required):
            raise ValueError(f'{name}: pose landmarks are unavailable in this video.')
        valid = pose.pose_found.to_numpy(dtype=bool).copy()
        for point in points:
            valid &= pose[point+'_visibility'].to_numpy() >= .5
        if name == 'Spine':
            direction = (xy(points[2])+xy(points[3])-xy(points[0])-xy(points[1]))/2
            sensors = ['Thoracic2', 'LumbarSpine', 'Pelvis']
        else:
            direction = xy(points[1])-xy(points[0])
            sensors = [name]
        valid &= np.isfinite(direction).all(axis=1) & (np.linalg.norm(direction, axis=1) > 1)
        speed = np.full(len(tv), np.nan)
        indices = np.flatnonzero(valid)
        for run in np.split(indices, np.flatnonzero(np.diff(indices)>1)+1):
            if len(run) < 7:
                continue
            angle = np.unwrap(np.arctan2(direction[run, 1], direction[run, 0]))
            speed[run] = gaussian_filter1d(np.abs(np.gradient(gaussian_filter1d(angle, 2), tv[run])), 2)
        if np.isfinite(speed).mean() < .3:
            raise ValueError(f'{name}: insufficient visible motion; choose a visible segment.')
        motion = gyro_magnitude(meva, sensors)
        if motion is None:
            raise ValueError(f'{name}: MEVA angular velocity is unavailable.')
        motion = gaussian_filter1d(motion, max(1, .12/np.median(np.diff(tm))))
        def scan(region=None):
            result = []
            for lag in lags:
                aligned = np.interp(tv+lag, tm, motion, left=np.nan, right=np.nan)
                mask = np.isfinite(speed)&np.isfinite(aligned)&(tv >= .5)
                if region is not None:
                    mask &= region
                result.append(float(np.corrcoef(speed[mask], aligned[mask])[0, 1]) if mask.sum() >= 80 and np.std(speed[mask]) > 1e-8 and np.std(aligned[mask]) > 1e-8 else np.nan)
            return np.asarray(result)
        curve = scan()
        if not np.isfinite(curve).any():
            raise ValueError(f'{name}: no usable variation for MP synchronization.')
        i = int(np.nanargmax(curve))
        if curve[i] < .4 or abs(lags[i]) >= 6.9:
            raise ValueError(f'{name}: ambiguous correlation or search boundary reached.')
        halves = []
        middle = (tv[0]+tv[-1])/2
        for region in [tv < middle, tv >= middle]:
            half = scan(region)
            j = int(np.nanargmax(half)) if np.isfinite(half).any() else None
            halves.append(None if j is None else dict(offset_s=float(lags[j]), correlation=float(half[j])))
        if any(h is None or abs(h['offset_s']-lags[i]) > .3 for h in halves):
            raise ValueError(f'{name}: first/second-half estimates disagree; inspect the video or choose another segment.')
        reports.append(dict(segment=name, offset_s=float(lags[i]), correlation=float(curve[i]), visible_fraction=float(np.isfinite(speed).mean()), halves=halves))
        curves.append(curve)
    if np.ptp([r['offset_s'] for r in reports]) > .3:
        raise ValueError('Selected MP segments disagree by more than 0.3 seconds.')
    combined = np.nanmean(curves, axis=0)
    i = int(np.nanargmax(combined))
    return dict(method='MP Method', method_version=3, selected_segments=list(segments), signals=reports,
                combined_offset_s=float(lags[i]), combined_score=float(combined[i]),
                convention='t_meva = t_video + offset_s',
                comparison='Image-plane segment angular speed vs MEVA segment gyro magnitude; Spine uses mean torso gyro magnitudes, not quaternion addition.',
                warning='2D projection and occlusion affect matching; correlation does not guarantee frame accuracy.')
