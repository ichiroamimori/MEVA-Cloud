import csv
from pathlib import Path
import numpy as np

def sensor_csv(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:
        reader=csv.reader(f);header=next(reader);rows=list(reader)
    times=np.array([int(r[0]) for r in rows],dtype=np.int64)
    values=np.array([[float(v) for v in r[1:]] for r in rows])
    if len(times)<2 or np.any(np.diff(times)<=0) or not np.isfinite(values).all():raise ValueError(f'Invalid sensor CSV: {path}')
    return header,times,values

def meva_csv(path,header_row=8):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:
        reader=csv.reader(f);preamble=[next(reader) for _ in range(header_row-1)];header=[s.strip() for s in next(reader)]
        values=np.array([[float(v) for v in row] for row in reader if row])
    if not np.isfinite(values).all():raise ValueError('MEVA contains invalid values')
    return preamble,header,values

def write_csv(path,header,times,values,valid=None):
    with Path(path).open('x',encoding='utf-8',newline='') as f:
        out=csv.writer(f);out.writerow(header+(['valid'] if valid is not None else []))
        for i,(t,v) in enumerate(zip(times,values,strict=True)):
            out.writerow([str(int(t))]+[float(x) if np.isfinite(x) else '' for x in v]+([int(valid[i])] if valid is not None else []))
