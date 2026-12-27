from compare_upstream import *
import copy

up=ET.parse(OUT/'k1/K1_22dof.xml').getroot()
lo=ET.parse(ROOT/'server/robots/booster/k1/K1_22dof.xml').getroot()
removed=[]
for parent in up.iter():
    for node in list(parent):
        if node.tag=='body' and node.get('name') in ('head_realsense_rgb_link','head_booster_stereo_rgb_link'):
            removed.append(node.attrib); parent.remove(node)
mapping={a.get('name'):b.get('name') for a,b in zip(up.findall('.//body'),lo.findall('.//body'))}
mapping.update({a.get('name'):b.get('name') for a,b in zip(up.findall('.//worldbody//joint'),lo.findall('.//worldbody//joint'))})
for node in up.iter():
    for key in ('name','joint'):
        if node.get(key) in mapping: node.set(key,mapping[node.get(key)])
for a,b in zip(up.findall('.//worldbody//joint'),lo.findall('.//worldbody//joint')):
    if b.get('range') is not None: a.set('range',b.get('range'))
def canonical(node):
    return [node.tag,sorted(node.attrib.items()),[canonical(c) for c in node]]
residual=[]
def compare(a,b,path=''):
    path += '/'+a.tag+'['+str(a.get('name',''))+']'
    if a.tag!=b.tag or a.attrib!=b.attrib: residual.append({'path':path,'official':a.attrib,'current':b.attrib})
    if len(a)!=len(b): residual.append({'path':path,'children':[len(a),len(b)]})
    for x,y in zip(a,b): compare(x,y,path)
compare(up,lo)
r={'after_name_and_range_normalization_and_camera_removal_equal':canonical(up)==canonical(lo),'residual':residual,'removed_official_camera_frames':removed,'name_mapping':mapping}
(OUT/'k1_structure_check.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
print(json.dumps(r,indent=2))
