from compare_upstream import *

data=json.loads((OUT/'results.json').read_text(encoding='utf-8'))
summary=[]
for s in data['sources']:
    local=ROOT/'server/robots'/('booster/k1' if s['label']=='k1' else 'unitree/g1')
    for item in s['inventory']:
        item['lf_equal']=item['exact_equal'] or item['lf_equal']
    meshes=[x for x in s['inventory'] if x['path'].lower().endswith(('.stl','.obj'))]
    summary.append({'label':s['label'],'date':s['commit_date'],'mesh_count':len(meshes),'meshes_exact_equal':sum(x['exact_equal'] for x in meshes),
        'different_or_missing':[x['path'] for x in s['inventory'] if not x['lf_equal']],
        'local_only':s['local_only'] if s['label']!='g1_mujoco' else 'See inventory'})
    (OUT/s['label']/'comparison.json').write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf-8')
    for model in s['models']:
        name=model['path']; b=(OUT/s['label']/name).read_bytes()
        if (local/name).is_file():
            lb=(local/name).read_bytes()
            diff=''.join(difflib.unified_diff(normalized(b).decode('utf-8-sig').splitlines(True),normalized(lb).decode('utf-8-sig').splitlines(True),fromfile='upstream/'+name,tofile='current/'+name))
            (OUT/s['label']/(name+'.diff')).write_text(diff,encoding='utf-8')
(OUT/'results.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
sha='486da0f864016676de6dab724fd60a8a551655d1'
tree=api('BoosterRobotics/booster_assets/git/trees/'+sha+'?recursive=1')
(OUT/'k1_history'/'upstream_tree.json').write_text(json.dumps(tree,indent=2),encoding='utf-8')
rows=[]
for x in tree['tree']:
    if x['type']!='blob' or not x['path'].startswith('robots/K1/'): continue
    name=x['path'][10:]; p=ROOT/'server/robots/booster/k1'/name
    b=p.read_bytes() if p.is_file() else None
    rows.append({'path':name,'sha':x['sha'],'exact_equal':b is not None and blob_sha(b)==x['sha'], 'same_or_lf':b is not None and (blob_sha(b)==x['sha'] or blob_sha(normalized(b))==x['sha'])})
(OUT/'k1_history'/'inventory.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
summary.append({'label':'k1_initial','files':len(rows),'exact':sum(x['exact_equal'] for x in rows),'same_or_lf':sum(x['same_or_lf'] for x in rows),'different':[x['path'] for x in rows if not x['same_or_lf']]})
# Attribute-level comparison, avoiding text formatting noise.
u=ET.parse(OUT/'k1/K1_22dof.xml').getroot(); l=ET.parse(ROOT/'server/robots/booster/k1/K1_22dof.xml').getroot()
uj=[j for j in u.findall('.//worldbody//joint') if j.get('type')!='free']; lj=[j for j in l.findall('.//worldbody//joint') if j.get('type')!='free']
joints=[{'official':a.attrib,'current':b.attrib} for a,b in zip(uj,lj)]
(OUT/'k1_joint_comparison.json').write_text(json.dumps(joints,indent=2),encoding='utf-8')
summary.append({'label':'k1_joints','count':[len(uj),len(lj)],'axis_equal':all(a.get('axis')==b.get('axis') for a,b in zip(uj,lj)),'range_different':sum(a.get('range')!=b.get('range') for a,b in zip(uj,lj))})
(OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(summary,ensure_ascii=False,indent=2))
