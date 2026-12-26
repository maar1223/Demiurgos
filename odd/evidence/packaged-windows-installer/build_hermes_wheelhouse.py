import json, re, sys, urllib.request, hashlib
from pathlib import Path
from packaging.markers import Marker
from packaging.utils import parse_wheel_filename
from packaging.tags import cpython_tags, compatible_tags

REQ = Path('/tmp/opencode/hermes-req.txt')
OUT = Path('/tmp/opencode/hermes-wheelhouse')
OUT.mkdir(parents=True, exist_ok=True)

ENV = {
    'implementation_name': 'cpython',
    'implementation_version': '3.14.9',
    'os_name': 'nt',
    'platform_machine': 'AMD64',
    'platform_release': '10',
    'platform_system': 'Windows',
    'platform_version': '10.0.19045',
    'python_full_version': '3.14.9',
    'python_version': '3.14',
    'platform_python_implementation': 'CPython',
    'sys_platform': 'win32',
    'extra': '',
}
TAGS = {t for t in cpython_tags(python_version=(3, 14), platforms=['win_amd64', 'any'], abis=['cp314', 'abi3', 'none'])}
TAGS |= set(compatible_tags(python_version=(3, 14), interpreter='cp314', platforms=['win_amd64', 'any']))
# add a few explicit abi3 cp3x win tags (cpython_tags should cover)
TAGS |= {t for t in cpython_tags(python_version=(3, 14), platforms=['win_amd64'])}

lines = REQ.read_text(encoding='utf-8').splitlines()
reqs = []
i = 0
while i < len(lines):
    line = lines[i].strip()
    if line.endswith('\\'):
        line = line[:-1].rstrip()
    if not line or line.startswith('#'):
        i += 1; continue
    hashes = []
    j = i + 1
    while j < len(lines) and lines[j].strip().startswith('--hash='):
        hl = lines[j].strip()
        if hl.endswith('\\'): hl = hl[:-1].rstrip()
        hashes.append(hl.split('=', 1)[1].split(':')[-1].strip())
        j += 1
    if ' @ ' in line:
        i = j; continue
    m = re.match(r'^([A-Za-z0-9_.\-\[\]]+)\s*==\s*([^\s;]+)\s*(?:;\s*(.*))?$', line)
    if not m:
        print('UNPARSED', line, file=sys.stderr); i = j; continue
    name, version, marker = m.groups()
    if marker:
        try:
            ok = Marker(marker).evaluate(ENV)
        except Exception as e:
            print('MARKER-ERR', name, marker, e, file=sys.stderr); ok = False
        if not ok:
            i = j; continue
    reqs.append((name, version, set(hashes)))
    i = j

print('selected requirements:', len(reqs))
missing = []
for name, version, hashes in reqs:
    url = f'https://pypi.org/pypi/{name}/{version}/json'
    try:
        data = json.load(urllib.request.urlopen(url, timeout=30))
    except Exception as e:
        missing.append((name, version, f'pypi {e}')); continue
    candidates = []
    for f in data.get('urls', []):
        fn = f['filename']
        if not fn.endswith('.whl'): continue
        dig = (f.get('digests') or {}).get('sha256', '')
        if hashes and dig not in hashes: continue
        try:
            _, _, _, wtags = parse_wheel_filename(fn)
        except Exception:
            continue
        if not (wtags & TAGS): continue
        # score: exact cp314-cp314 > abi3 > none > any; prefer hash present
        score = 0
        for t in wtags & TAGS:
            tag = str(t)
            if tag.startswith('cp314-cp314-win'): score = max(score, 5)
            elif tag.startswith('cp314-abi3'): score = max(score, 4)
            elif 'abi3' in tag: score = max(score, 3 if hashes else 2)
            elif tag.endswith('none-any'): score = max(score, 1)
            else: score = max(score, 2)
        candidates.append((score if hashes else 0, f))
    if not candidates:
        missing.append((name, version, 'no compatible win_amd64 wheel matching lock hashes' if hashes else 'no compatible win_amd64 wheel')); continue
    # sort by score then prefer matching hash
    candidates.sort(key=lambda c: (c[0], (c[1].get('digests') or {}).get('sha256','') in hashes), reverse=True)
    chosen = candidates[0][1]
    fn = chosen['filename']
    dest = OUT / fn
    if not dest.exists():
        print('downloading', fn, file=sys.stderr)
        urllib.request.urlretrieve(chosen['url'], dest)
    # verify hash
    dig = hashlib.sha256(dest.read_bytes()).hexdigest()
    if hashes and dig not in hashes:
        missing.append((name, version, f'hash mismatch {fn}')); dest.unlink(missing_ok=True); continue
    print('OK', fn)
print('MISSING:', missing)
print('total files:', len(list(OUT.glob('*.whl'))))
