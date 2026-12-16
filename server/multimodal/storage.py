import json,re,os
from pathlib import Path
from server.retarget_config_store import workspace_root

def capsule_path(capsule_id):
    if not re.fullmatch(r'\d{10}',capsule_id):raise ValueError('Invalid Capsule ID')
    root=(workspace_root()/'users/local_user/capsules').resolve();path=(root/capsule_id).resolve()
    if path.parent!=root or not path.is_dir():raise ValueError('Capsule not found')
    return path

def within(root,relative):
    root=Path(root).resolve();p=(root/relative).resolve()
    if not p.is_relative_to(root) or p==root:raise ValueError('Invalid asset path')
    return p

def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))

def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8');os.replace(temp,path)

def inputs(capsule):
    from server.capsule_data import owner
    metadata=read(capsule/'metadata.json');capsule=owner(capsule);source=metadata.get('meva_source',{})
    meva=within(capsule,source.get('file',''))
    manifest=read(capsule/'sources/source.json')
    neon=[within(capsule/'sources',key) for key,v in manifest['sources'].items() if v['type']=='NEON']
    if len(neon)!=1:raise ValueError('デモではCAPSULE内のNEON収録は1件を指定してください')
    if not meva.is_file():raise ValueError('MEVA CSVがありません')
    return meva,neon[0],source
