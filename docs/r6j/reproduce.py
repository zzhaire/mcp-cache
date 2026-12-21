"""Build an isolated runtime from the frozen R2-E tree. No model calls by default."""
import argparse, hashlib, json, os, shutil, sys, tempfile
from pathlib import Path

D = Path(__file__).resolve().parent
root = D.parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('suite', choices=['main','ablation'])
parser.add_argument('--run', type=Path, help='new output directory, enables paid calls')
parser.add_argument('--limit', type=int)
parser.add_argument('--code-only', action='store_true')
args = parser.parse_args()
if not __debug__ or (args.run and args.code_only) or (args.limit and not args.run):
    parser.error('Use normal Python, --limit with --run, and --code-only separately')
work = tempfile.TemporaryDirectory()
lab = Path(work.name) / 'sandbox'
lab.mkdir()
for package in ['ours','exp_core','related_work']:
    shutil.copytree(root/package, lab/package, ignore=shutil.ignore_patterns('__pycache__'))
for name in ['data','configs','scripts','run','pyproject.toml','rc_policy.py']:
    (lab/name).symlink_to(root/name)
for stage in ['main','ablation']:
    for p in (D/stage).glob('*/*.py'):
        shutil.copyfile(p,lab/p.parent.name/p.name)
    if stage == args.suite:
        break
(lab.parent/'vectors.npz').symlink_to(D/'vectors.npz')
sys.path.insert(0,str(lab))
from exp_core import runner
from exp_core.settings import MODEL_CLI,MODEL_BACKEND
from exp_core.matrix import load_task_table,suite_sha256_for,task_sha256
from rc_policy import arm_for

def read(p):
    return json.loads(p.read_text())

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def arm(a):
 method,p=arm_for('Ours')
 pub=p['scheduler']['overrides']['publish']
 if a in ('FullCatalog','Compact','Fixed'):p['e2_catalog']=a
 if a in ('CacheOnly','Neither','NoM2'):pub['read_results']=False
 if a in ('DiscloseOnly','Neither','NoM2'):pub['serve_hits']=False
 if a=='FullState':pub['intent_selector']='full'
 if a.startswith('NoM'):p['disabled_modules']=[a[2:]]
 if a=='NoM4':pub['operations']=False
 return method,p

e2 = read(D/'ablation/lock.json')
lock = read(D/args.suite/'lock.json')
shared = lock['shared']
assert runner.code_sha256() == shared['code'], runner.code_sha256()
assert digest(D/'vectors.npz') == e2['vector_hash']
for a,h in e2['policy_hash'].items():
    if args.suite=='ablation' or a=='Ours':
        assert runner.policy_sha256(runner.resolve_policy(*arm(a)))==h, a
print(args.suite,'runtime, policy and vectors verified')
if args.code_only:
    sys.exit()
manifest = D/args.suite/('E1-294.json' if args.suite=='main' else 'ablation-cases.json')
cases = read(manifest)['cases']
by = {c['task_id']:c for c in cases}
table = load_task_table(datasets={'lab'})
ids = {t:task_sha256(table['lab'][t]) for t in by}
assert ids == lock['tasks'], [t for t in ids if ids[t]!=lock['tasks'][t]][:5]
assert suite_sha256_for(manifest.read_bytes(),cases,table=table)==shared['suite']
jobs = lock.get('jobs',[(t,'Ours') for t in by])
print(len(ids),'tasks verified, jobs:',len(jobs))
if not args.run:
    sys.exit()
if args.limit is not None and not 1<=args.limit<=len(jobs):
    parser.error('Invalid job limit')
assert MODEL_BACKEND=='traex' and Path(MODEL_CLI).resolve()==root/'scripts/flash_c1.py'
out = args.run.resolve()
out.mkdir(parents=True,exist_ok=False)
options = dict(audit=True,observe_reads=True,reuse_hint=False)
os.chdir(lab)
for t,a in jobs[:args.limit]:
    folder = out/t/a
    folder.mkdir(parents=True)
    method,p = arm(a)
    protocol = dict(model=shared['model'],params=shared['params'],options=options,
                    code=shared['code'],suite=shared['suite'],arm=a,policy=e2['policy_hash'][a],
                    adapter=digest(Path(MODEL_CLI)),opencode=digest(root/'scripts/flash_opencode.py'))
    encoded = json.dumps(protocol,sort_keys=True).encode()
    (folder/'protocol.json').write_bytes(encoded)
    row = runner.run_task('lab',t,shared['model'],method,folder,policy=p,case_id=t,
        case_split='heldout',scenario=by[t]['scenario'],lab_options=options.copy(),
        task_sha256=ids[t],suite_sha256=shared['suite'],
        run_config_sha256=hashlib.sha256(encoded).hexdigest(),**shared['params'])
    print(t,a,row['status'],flush=True)
    if row['status']!='completed' or row.get('usage_unknown_attempts'):
        sys.exit('Review run '+str(folder))
