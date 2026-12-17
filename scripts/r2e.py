"""Reproduce the R2-E candidate on S1-v2. Default to offline preflight."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from exp_core.matrix import load_task_table, suite_sha256_for, task_sha256
from exp_core.runner import code_sha256, policy_sha256, resolve_policy, run_task
from exp_core.settings import MODEL_BACKEND, MODEL_CLI
from rc_policy import arm_for

CONFIG = ROOT / 'configs/r2e'
LOCK = json.loads((CONFIG / 'lock.json').read_text())
MANIFEST = (CONFIG / 'S1-18.json').read_bytes()
CASES = json.loads(MANIFEST)['cases']
OPTIONS = dict(audit=True, observe_reads=True, reuse_hint=False)
PARAMS = dict(max_steps='reference', delay_ms=20, jitter_ms=5, seed=20261116)
MODEL = 'DeepSeek-V4.1-Flash'


def owner_and_id(t):
    """Apply the S1-v2 ticket correction to a generated BFCL task."""
    user,=t['users']
    initial=t['initial']['TicketAPI']
    w,=initial['ticket_queue']
    assert w['id']=='ticket_001' and 'created_by' not in w
    assert not initial.get('current_user')
    def rewrite(x):
        if isinstance(x,str):
            if x=='ticket_001':return 1
            return x.replace('"ticket_001"','1').replace('ticket_001','1')
        if isinstance(x,list):return [rewrite(z) for z in x]
        if isinstance(x,dict):return {k:rewrite(v) for k,v in x.items()}
        return x
    t=rewrite(t)
    for state in (t['initial'],t['expected']['final_state']):
        q=state['TicketAPI'];row,=q['ticket_queue']
        assert row['id']==1
        row['created_by']=user;q['ticket_counter']=2
    return t


def verify_data(prepare):
    table = load_task_table(datasets={'lab'})
    tasks = table['lab']
    missing = set(LOCK['tasks']) - tasks.keys()
    if missing:
        sys.exit(f'Missing {len(missing)} S1 tasks. Generate recon data first.')
    changes = {}
    for key, digest in LOCK['tasks'].items():
        if task_sha256(tasks[key]) == digest:
            continue
        if prepare and key.startswith('recon-bfcl-173-'):
            fixed = owner_and_id(tasks[key])
            if task_sha256(fixed) == digest:
                tasks[key] = changes[key] = fixed
                continue
        sys.exit(f'Task hash mismatch: {key}. For original BFCL-173 use --prepare.')
    if suite_sha256_for(MANIFEST, CASES, table=table) != LOCK['suite']:
        sys.exit('Unexpected S1-v2 suite hash')
    if changes:
        path = ROOT / 'data/recon-bfcl-tasks.json'
        rows = json.loads(path.read_text())
        revised = [changes.get(t['id'], t) for t in rows]
        backup = path.with_suffix('.json.before-r2e')
        with backup.open('xb') as f:
            f.write(path.read_bytes())
        path.write_text(json.dumps(revised, ensure_ascii=False, indent=1))
        verify_data(False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--prepare', action='store_true', help='Back up and repair generated BFCL-173 data')
    mode.add_argument('--run', type=Path, metavar='NEW_OUTPUT_DIR', help='Run 18 paid C1 tasks')
    args = parser.parse_args()
    if not __debug__:
        sys.exit('Run without -O')
    method, policy = arm_for('Ours')
    if code_sha256() != LOCK['code'] or policy_sha256(resolve_policy(method, policy)) != LOCK['policy']:
        sys.exit('R2-E code or policy hash mismatch')
    verify_data(args.prepare)
    print('R2-E code, policy and S1-v2 suite verified:', len(CASES))
    if not args.run:
        return
    if MODEL_BACKEND != 'traex' or Path(MODEL_CLI).resolve() != ROOT / 'scripts/flash_c1.py':
        sys.exit('Set model_backend to traex and model_cli to the absolute path of scripts/flash_c1.py')
    output = args.run.resolve()
    output.mkdir(parents=True, exist_ok=False)
    protocol = dict(model=MODEL, params=PARAMS, lab_options=OPTIONS, lock=LOCK,
                    adapters={name: hashlib.sha256((ROOT / 'scripts' / name).read_bytes()).hexdigest()
                              for name in ('flash_c1.py', 'flash_opencode.py')})
    encoded = json.dumps(protocol, sort_keys=True).encode()
    (output / 'protocol.json').write_bytes(encoded)
    for case in CASES:
        key = case['task_id']
        folder = output / key / 'Ours'
        folder.mkdir(parents=True)
        row = run_task('lab', key, MODEL, method, folder, policy=policy, case_id=key,
                       case_split='dev', scenario=case['scenario'], lab_options=OPTIONS.copy(),
                       task_sha256=LOCK['tasks'][key], suite_sha256=LOCK['suite'],
                       run_config_sha256=hashlib.sha256(encoded).hexdigest(), **PARAMS)
        print(key, row['status'], row.get('mcp_requests'), row.get('input_tokens'),
              row.get('output_tokens'), flush=True)
        if row['status'] != 'completed' or row.get('usage_unknown_attempts'):
            sys.exit(f'Check incomplete or unmetered run in {folder}')


if __name__ == '__main__':
    main()
