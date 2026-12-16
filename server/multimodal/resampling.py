"""Integer UTC grids and gap-aware interpolation. No filesystem or HTTP."""
from fractions import Fraction
import numpy as np
from scipy.interpolate import CubicSpline
from scipy.spatial.transform import Rotation, Slerp

def grid(start_ns,end_ns,fps):
    rate=Fraction(str(fps))
    if not 1<=float(rate)<=120:raise ValueError('fps must be between 1 and 120')
    n=((int(end_ns)-int(start_ns))*rate.numerator)//(1_000_000_000*rate.denominator)+1
    if n<2 or n>1_000_000:raise ValueError('Invalid output range')
    return np.array([int(start_ns)+(i*1_000_000_000*rate.denominator+rate.numerator//2)//rate.numerator for i in range(n)],dtype=np.int64)

def interpolate(times,values,target,max_gap_ns=50_000_000):
    times=np.asarray(times,dtype=np.int64);values=np.asarray(values,dtype=float)
    if len(times)<2 or np.any(np.diff(times)<=0) or not np.isfinite(values).all():raise ValueError('Invalid timestamp or values')
    origin=int(times[0]);x=(times-origin)/1e9;q=(np.asarray(target,dtype=np.int64)-origin)/1e9
    # Evaluate separately within segments, so a long gap cannot influence neighbors.
    output=np.full((len(target),)+values.shape[1:],np.nan);valid=np.zeros(len(target),dtype=bool)
    breaks=np.r_[0,np.flatnonzero(np.diff(times)>max_gap_ns)+1,len(times)]
    for a,b in zip(breaks[:-1],breaks[1:]):
        mask=(target>=times[a])&(target<=times[b-1])
        if b-a<2:continue
        output[mask]=CubicSpline(x[a:b],values[a:b],axis=0,extrapolate=False)(q[mask]);valid[mask]=True
    return output,valid

def nearest_indices(times,target):
    right=np.searchsorted(times,target).clip(0,len(times)-1);left=(right-1).clip(0)
    return np.where(np.abs(times[left]-target)<=np.abs(times[right]-target),left,right)

def quaternion_resample(times,wxyz,target):
    x=(times-times[0])/1e9;q=(target-times[0])/1e9
    rot=Rotation.from_quat(np.asarray(wxyz)[:,[1,2,3,0]])
    return Slerp(x,rot)(q).as_quat()[:,[3,0,1,2]]
