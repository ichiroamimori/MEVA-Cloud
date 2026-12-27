from compare_upstream import *
from urllib.parse import quote

repo = 'BoosterRobotics/booster_assets'
results = []
for filename in ['K1_22dof.xml','K1_22dof.urdf']:
    path = 'robots/K1/' + filename
    commits = api(repo + '/commits?path=' + quote(path) + '&per_page=100')
    local = (ROOT/'server/robots/booster/k1'/filename).read_bytes()
    for c in commits:
        sha = c['sha']
        b = get(f'https://raw.githubusercontent.com/{repo}/{sha}/{path}')
        dest = OUT/'k1_history'/sha
        dest.mkdir(parents=True,exist_ok=True)
        (dest/filename).write_bytes(b)
        diff = ''.join(difflib.unified_diff(normalized(b).decode('utf-8-sig').splitlines(True), normalized(local).decode('utf-8-sig').splitlines(True),fromfile='upstream/'+filename,tofile='current/'+filename))
        (dest/(filename+'.diff')).write_text(diff,encoding='utf-8')
        r = {'file':filename,'commit':sha,'date':c['commit']['committer']['date'],'message':c['commit']['message'],'lf_equal':normalized(b)==normalized(local),'diff_lines':len(diff.splitlines())}
        results.append(r)
        print(json.dumps(r,ensure_ascii=False),flush=True)
(OUT/'k1_history.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
