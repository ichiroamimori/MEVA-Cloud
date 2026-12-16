"""Recoverable multi-file publication; original source files are never targets."""
import shutil
from pathlib import Path
from .storage import read,within,atomic_json

def publish(cap,stage,result):
    metadata=read(cap/'metadata.json');dest=cap/'capsule/capsule.json'
    previous=read(dest) if dest.exists() else None
    atomic_json(stage/'previous_capsule.json',previous or {})
    atomic_json(stage/'previous_metadata.json',metadata)
    applied=[]
    try:
        for file in (stage/'output').rglob('*'):
            if not file.is_file():continue
            relative=file.relative_to(stage/'output')
            if relative.parts[0] not in {'capsule','preprocessing'}:raise ValueError('Invalid output target')
            target=within(cap,relative);saved=stage/'previous_files'/relative
            target.parent.mkdir(parents=True,exist_ok=True);existed=target.exists()
            if existed:saved.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,saved)
            file.replace(target);applied.append((target,saved,existed))
        atomic_json(dest,result)
        updated={**metadata,'preparation_status':'synchronized','preprocessing_reference':{'owner_capsule_id':result.get('preprocessing',{}).get('owner_capsule_id',cap.name),'directory':'preprocessing'}}
        atomic_json(cap/'metadata.json',updated)
    except BaseException:
        for target,saved,existed in reversed(applied):
            if existed:shutil.copy2(saved,target)
            elif target.is_file():target.unlink()
        if previous is not None:atomic_json(dest,previous)
        elif dest.exists():dest.unlink()
        atomic_json(cap/'metadata.json',metadata)
        raise
