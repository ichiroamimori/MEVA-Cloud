"""NEON project window_imu_offsets.py correlation, separated from Excel I/O."""
import numpy as np

def estimate_offset(neon_gyro, meva_gyro, valid=None, *, hz=100, window_seconds=5, search_seconds=5):
    neon=np.linalg.norm(np.asarray(neon_gyro,dtype=float),axis=1)
    meva=np.linalg.norm(np.asarray(meva_gyro,dtype=float),axis=1)
    if not np.isfinite(neon).all() or not np.isfinite(meva).all():
        raise ValueError('IMU contains non-finite values')
    window=int(hz*window_seconds);limit=int(hz*search_seconds)
    valid=np.ones(len(neon),dtype=bool) if valid is None else np.asarray(valid,dtype=bool)
    results=[]
    for start in range(0,len(neon)-window+1,hz):
        if not valid[start:start+window].all():continue
        a=neon[start:start+window];scores={}
        if np.std(a)<1e-8:continue
        for lag in range(-limit,limit+1):
            j=start+lag
            if j<0 or j+window>len(meva):continue
            b=meva[j:j+window]
            if np.std(b)<1e-8:continue
            scores[lag]=float(np.corrcoef(a,b)[0,1])
        if not scores:continue
        best=max(scores,key=scores.get);fraction=float(best)
        if best-1 in scores and best+1 in scores:
            left,mid,right=scores[best-1],scores[best],scores[best+1]
            curvature=left-2*mid+right
            if curvature<0:
                delta=.5*(left-right)/curvature
                if abs(delta)<=.5:fraction+=delta
        results.append(dict(start_s=start/hz,lag_samples=best,lag_subsample=fraction,correlation=scores[best]))
    if len(results)<2:raise ValueError('同期推定に十分な有効IMU窓がありません（5秒窓、長い欠落は除外）')
    median=float(np.median([r['lag_subsample'] for r in results]))
    confidence=float(np.median([r['correlation'] for r in results]))
    if confidence<.6 or abs(median)>=limit-1:
        raise ValueError('同期推定の信頼度が不足、または探索範囲の端です。入力・切り出し範囲を確認してください')
    lag=int(np.rint(median))
    return dict(lag_samples=lag,rate_hz=hz,offset_seconds=lag/hz,median_correlation=confidence,
                windows=results,method='NEON window correlation; rounded median; constant offset',
                convention='NEON[i] corresponds to MEVA[i+lag]; MEVA UTC = NEON first IMU UTC + (MEVA index-lag)/100')
