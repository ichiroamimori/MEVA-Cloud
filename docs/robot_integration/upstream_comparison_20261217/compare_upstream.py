"""Read public manufacturer data; write evidence only beside this new script."""
from pathlib import Path
import concurrent.futures
import difflib
import hashlib
import json
import urllib.request
import xml.etree.ElementTree as ET

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
SOURCES = [
    ('g1_ros', 'unitreerobotics/unitree_ros', 'master', 'robots/g1_description', 'unitree/g1', 'g1_29dof'),
    ('g1_mujoco', 'unitreerobotics/unitree_mujoco', 'main', 'unitree_robots/g1', 'unitree/g1', 'g1_29dof'),
    ('k1', 'BoosterRobotics/booster_assets', 'main', 'robots/K1', 'booster/k1', 'K1_22dof'),
]

def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'MEVA-model-comparison'})
    with urllib.request.urlopen(req, timeout=45) as r:
        return r.read()

def api(path):
    return json.loads(get('https://api.github.com/repos/' + path))

def normalized(b):
    return b.replace(b'\r\n', b'\n')

def blob_sha(b):
    return hashlib.sha1(b'blob ' + str(len(b)).encode() + b'\0' + b).hexdigest()

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    tracked = list((ROOT / 'server/robots').rglob('*'))
    before = {str(p.relative_to(ROOT)): digest(p) for p in tracked if p.is_file()}
    results = []
    for label, repo, branch, prefix, localdir, stem in SOURCES:
        print('Inspecting ' + repo, flush=True)
        head = api(repo + '/commits/' + branch)
        sha = head['sha']
        tree = api(repo + '/git/trees/' + sha + '?recursive=1')
        if tree.get('truncated'):
            raise RuntimeError('Truncated tree ' + repo)
        entries = {x['path'][len(prefix)+1:]: x for x in tree['tree']
                   if x['type'] == 'blob' and x['path'].startswith(prefix + '/')}
        dest = OUT / label
        dest.mkdir(exist_ok=True)
        (dest / 'upstream_tree.json').write_text(json.dumps(tree, indent=2), encoding='utf-8')
        local = ROOT / 'server/robots' / localdir
        inventory = []
        for name, entry in sorted(entries.items()):
            p = local / name
            b = p.read_bytes() if p.is_file() else None
            inventory.append({'path': name, 'upstream_blob_sha1': entry['sha'],
                              'upstream_size': entry.get('size'),
                              'local_exists': b is not None,
                              'exact_equal': blob_sha(b) == entry['sha'] if b is not None else False,
                              'lf_equal': (blob_sha(b) == entry['sha'] or blob_sha(normalized(b)) == entry['sha']) if b is not None else False})
        selected = [n for n in entries if n in (stem+'.xml', stem+'.urdf', 'README.md', 'LICENSE', 'LICENSE.txt')]
        comparisons = []
        for name in selected:
            b = get(f'https://raw.githubusercontent.com/{repo}/{sha}/{prefix}/{name}')
            p = dest / name
            p.write_bytes(b)
            lb = (local / name).read_bytes() if (local/name).is_file() else None
            item = {'path': name, 'sha256': hashlib.sha256(b).hexdigest(),
                    'exact_equal': lb == b, 'lf_equal': normalized(lb) == normalized(b) if lb else False}
            if lb is not None:
                diff = ''.join(difflib.unified_diff(normalized(b).decode('utf-8-sig').splitlines(True), normalized(lb).decode('utf-8-sig').splitlines(True), fromfile='upstream/'+name, tofile='current/'+name))
                (dest / (name + '.diff')).write_text(diff, encoding='utf-8')
            comparisons.append(item)
        # Hash inventory covers binary meshes without downloading a second copy.
        local_only = [str(p.relative_to(local)).replace('\\','/') for p in local.rglob('*')
                      if p.is_file() and str(p.relative_to(local)).replace('\\','/') not in entries]
        result = {'label': label, 'repository': repo, 'commit': sha,
                  'commit_date': head['commit']['committer']['date'], 'prefix': prefix,
                  'inventory': inventory, 'local_only': sorted(local_only), 'models': comparisons}
        results.append(result)
        (dest/'comparison.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'label': label,'commit':sha,'models':comparisons,
                          'inventory_count':len(inventory),'same':sum(x['exact_equal'] for x in inventory),
                          'different_present':[x['path'] for x in inventory if x['local_exists'] and not x['lf_equal']],
                          'local_only':local_only},ensure_ascii=False),flush=True)
    after = {str(p.relative_to(ROOT)): digest(p) for p in tracked if p.is_file()}
    (OUT/'results.json').write_text(json.dumps({'sources':results,'existing_robot_files_unchanged':before==after,'checked_files':len(before)},ensure_ascii=False,indent=2),encoding='utf-8')
    print('Existing robot files unchanged: ' + str(before == after), flush=True)

if __name__ == '__main__':
    main()
