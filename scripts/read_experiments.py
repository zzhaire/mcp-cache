"""Build development read-observation cases; plan/run paired ablations.

Commands are dry-run by default. --execute opts into real model calls.
Existing policy fragments are passed with --ours-policy-file, not --config.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from exp_core.lab.harness import load_tasks
from exp_core.scheduler_policy import resolve

POLICIES = {
    'selective': 'exp1-ours-rsi.json',
    'no_m2': 'exp2-no-m2.json',
    'all_budgeted': 'exp2-disclose-all-budgeted.json',
    'all_full': 'exp2-disclose-all.json',
}


def build_observation():
    """One common dev source per dataset, six conditions, never model outcomes."""
    tasks = load_tasks()
    wording = json.loads((ROOT / 'data/wording-cases.json').read_text())['cases']
    rows = []
    for dataset in ('appworld', 'bfcl', 'tau2'):
        pool = json.loads((ROOT / f'data/recon-{dataset}-cases.json').read_text())['cases']
        sources = sorted({c['source_task_id'] for c in pool if c['split'] == 'dev'},
                         key=lambda s: hashlib.sha256(('20261116:' + s).encode()).hexdigest())
        for source in sources:
            available = {c['scenario']: c for c in pool + wording
                         if c['source_dataset'] == dataset and c['source_task_id'] == source
                         and c['split'] == 'dev'}
            families = ('repeat_read', 'gain_revisit', 'gain_handoff', 'external_slow',
                        'external_slow_quiet', 'steady_again')
            if not set(families) <= available.keys():
                continue
            selected = [available[f] for f in families]
            if any(max(len(g['steps']) + 1 for g in tasks[c['task_id']]['gold']) > 16
                   or len(tasks[c['task_id']]['gold'][0]['steps']) > 10 for c in selected):
                continue
            rows.extend(selected)
            break
        else:
            raise ValueError(f'No common dev source satisfying all conditions for {dataset}')
    return {'version': 'read-observation-dev-v1', 'suite': 'lab', 'seed': 20261116,
            'note': 'Development observation only: six conditions on one common source per dataset. '
                    'Selected by seeded source order and reference length, never model outcomes. '
                    'Small diagnostic set, not a heldout estimate.',
            'cases': [{**c, 'order': i} for i, c in enumerate(rows)]}


def plan(args):
    policies = {
        'm2': ['selective', 'no_m2'],
        'disclosure': ['selective', 'all_budgeted', 'all_full'],
        'observation': ['bare', 'selective', 'all_budgeted', 'all_full'],
    }[args.experiment]
    manifest = (ROOT / 'data/read-observation-cases.json' if args.experiment == 'observation'
                else ROOT / f'data/{args.suite}-cases.json')
    split = 'dev' if args.experiment == 'observation' or args.suite in ('smoke', 'rsi-smoke', 'smoke-v2') else 'heldout'
    commands = []
    for label in policies:
        cmd = [sys.executable, str(ROOT / 'run'), 'smoke' if split == 'dev' else 'full',
               '--manifest', str(manifest), '--split', split,
               '--methods', 'bare' if label == 'bare' else 'ours',
               '--model', args.model, '--workers', str(args.workers),
               '--repeats', str(args.repeats), '--seed', str(args.seed),
               '--results-root', str(args.results_root / args.experiment / label),
               '--observe-reads']
        if label != 'bare':
            path = ROOT / 'configs/experiments' / POLICIES[label]
            policy = json.loads(path.read_text())
            assert resolve(policy['scheduler'])['session']['confirm_sign_in'] == 'never'
            cmd += ['--ours-policy-file', str(path)]
        if not args.execute:
            cmd.append('--dry-run')
        commands.append((label, cmd))
    return commands


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', action='store_true', help='write the 18-case development manifest')
    parser.add_argument('--experiment', choices=['m2', 'disclosure', 'observation'])
    parser.add_argument('--suite', choices=['smoke', 'main', 'rsi', 'rsi-smoke', 'main-v2', 'smoke-v2'], default='smoke')
    parser.add_argument('--model', default='DeepSeek-V4.1-Flash')
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--seed', type=int, default=20261116)
    parser.add_argument('--results-root', type=Path, default=ROOT / 'results/read-experiments-v1')
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args(argv)
    if args.build:
        document = build_observation()
        path = ROOT / 'data/read-observation-cases.json'
        path.write_text(json.dumps(document, ensure_ascii=False, indent=1) + '\n')
        print(f'{len(document["cases"])} dev cases -> {path}')
    if args.experiment:
        for label, command in plan(args):
            print(json.dumps({'arm': label, 'command': command}, ensure_ascii=False), flush=True)
            completed = subprocess.run(command, cwd=ROOT)
            if completed.returncode:
                return completed.returncode
    elif not args.build:
        parser.error('use --build or --experiment')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
