"""Paired development runs of four publication modes, on independent full tasks."""
import argparse
import concurrent.futures
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from field_pilot import REFERENCE, ROOT, pub, runner, select_fields

CASES = (
    'recon-tau2-1-gain_pipeline',
    'recon-appworld-e3d6c94_2-gain_pipeline',
    'recon-tau2-3-gain_sessions',
    'recon-tau2-4-gain_tasks',
    'recon-tau2-0-repeat_read',
)
ARMS = ('selective', 'projected', 'all_budgeted', 'all_full')
LINE_FIELDS = {'contract': 'contract_end_date', 'plan': 'plan_id',
               'roaming': 'roaming_enabled', 'device': 'device_id'}


def project(runtime, scope, budget, shown, visible, limit, **opts):
    question = (opts.get('question') or '').lower()
    if 'playlist "' in question or 'album "' in question:
        return select_fields(runtime, scope, budget, shown, visible, limit, **opts)
    base = pub.collect_replacements(runtime, scope, budget, shown, visible, limit, **opts)
    clauses = re.split(r'[;,.]', question)
    group_fields = set()
    individual = {}
    usage = set()
    for clause in clauses:
        fields = {field for word, field in LINE_FIELDS.items()
                  if re.search(r'\b' + word + r'\b', clause)}
        if 'each line' in clause:
            group_fields.update(fields)
        for line in re.findall(r'\bline (l\d+)\b', clause):
            individual.setdefault(line.upper(), set()).update(fields)
            if 'gb' in clause:
                usage.add(line.upper())
    bills = 'each bill' in question and 'amount due' in question
    if not (group_fields or any(individual.values()) or usage or bills):
        return base

    items, _, identities = pub.collect_replacements(runtime, scope, budget, set(), visible,
                                                   limit, disclose_all=True)
    accounts = {}
    for item in items:
        value = item['values']
        if isinstance(value, dict) and value.get('customer_id') and isinstance(value.get('line_ids'), list):
            accounts.setdefault(value['customer_id'], set()).update(value['line_ids'])
    explicit = {code.upper() for code in re.findall(r'\bc\d+\b', question)}
    possible = explicit or set(accounts)
    account = next(iter(possible)) if len(possible) == 1 else None
    # Prefer membership and bill rows before the individual line details.
    parents, children = [], []
    for key, item in zip(identities, items):
        if key in shown:
            continue
        value = item['values']
        content = None
        dest = children
        if item['call'] == 'get_bills_for_customer' and bills and account and (
                item['arguments'].get('customer_id') == account and isinstance(value, list)):
            if value and all(isinstance(row, dict) and {'bill_id', 'total_due'} <= row.keys()
                             and row.get('customer_id', account) == account for row in value):
                content = {'bills': [{k: row[k] for k in ('bill_id', 'total_due')} for row in value],
                           '_omitted': ['other bill fields']}
                dest = parents
        elif isinstance(value, dict):
            fields = set()
            if group_fields and account and value.get('customer_id') == account and 'line_ids' in value:
                fields = {'customer_id', 'line_ids'}
                dest = parents
            line = value.get('line_id')
            if item['call'] == 'get_details_by_id' and line:
                fields.update(individual.get(line, ()))
                if line in accounts.get(account, set()):
                    fields.update(group_fields)
            if item['call'] == 'get_data_usage' and line in usage:
                fields.add('data_used_gb')
            if fields and fields <= value.keys():
                if line:
                    fields.add('line_id')
                content = {k: value[k] for k in sorted(fields)}
                content['_omitted'] = sorted(set(value) - fields)
        if content is not None and pub._json_bytes(content) <= opts['full_max_bytes']:
            dest.append((key, {**item, 'values': content}))
    chosen = {}
    used = 0
    for key, item in parents + children + list(zip(base[2], base[0])):
        size = pub._json_bytes(item)
        if key not in chosen and len(chosen) < limit and used + size <= budget:
            chosen[key] = item
            used += size
    return list(chosen.values()), used, list(chosen)


def run_cell(case, arm, directory):
    domain = case.split('-')[1]
    manifest = json.loads((ROOT / f'data/recon-{domain}-cases.json').read_text())['cases']
    record = next(c for c in manifest if c['case_id'] == case and c['split'] == 'dev')
    settings = {'budget_bytes': 8192}
    if arm in ('all_budgeted', 'all_full'):
        settings['focus'] = 'all'
    if arm == 'all_full':
        settings['disclose_all'] = True
    selector = project if arm == 'projected' else pub.collect_replacements
    generate = runner.generate

    def observed(model, context, trace, **options):
        messages = json.loads(context.rsplit('Conversation:\n', 1)[1])
        block = next((m['content'] for m in reversed(messages) if m['role'] == 'runtime'), '')
        items = []
        if pub.REPLACEMENTS_PREFACE in block:
            items, _ = json.JSONDecoder().raw_decode(block.split(pub.REPLACEMENTS_PREFACE, 1)[1])
        with (directory / 'disclosure.jsonl').open('a') as out:
            print(json.dumps({'items': items, 'publication_bytes': len(json.dumps(items, separators=(',', ':')).encode()) if items else 0,
                              'question_hash': hashlib.sha256(next(m['content'] for m in reversed(messages)
                                                                  if m['role'] == 'user').encode()).hexdigest()}), file=out)
        return generate(model, context, trace, **options)

    with patch.object(runner, 'collect_replacements', selector), patch.object(runner, 'generate', observed):
        row = runner.run_task('lab', case, 'claude-haiku-5-5', 'ours', directory,
                              max_steps=REFERENCE, delay_ms=20, jitter_ms=5, seed=20261116,
                              policy={'scheduler': {'base': 'unified_team', 'overrides': {'publish': settings}}},
                              case_id=case, scenario=record['scenario'], case_split='dev',
                              lab_options={'observe_reads': True, 'repair_cli_arguments': True,
                                           'disclosure_trial': arm, 'trial_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    print(case, arm, row['status'], row.get('error', ''), flush=True)
    return row['status'] == 'completed'


def attempt(out, cell):
    repeat, case, arm = cell
    base = out / f'r{repeat}' / case / arm
    for number in range(1, 3):
        path = base / f'attempt-{number}'
        if path.exists():
            if any(json.loads(p.read_text())['status'] == 'completed' for p in path.glob('*.result.json')):
                return True
            continue
        path.mkdir(parents=True)
        with (path / 'run.log').open('w') as log:
            result = subprocess.run([sys.executable, __file__, str(path), '--cell', case, arm],
                                    stdout=log, stderr=subprocess.STDOUT)
        if result.returncode == 0:
            return True
    return False


def run_queue(out):
    cells = [(repeat, case, ARMS[(i + j + repeat - 1) % len(ARMS)])
             for repeat in range(1, 4) for j, case in enumerate(CASES) for i in range(len(ARMS))]
    (out / 'matrix.json').write_text(json.dumps(cells, indent=2))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(attempt, out, cell): cell for cell in cells}
        ok = True
        for future in concurrent.futures.as_completed(futures):
            completed = future.result()
            print(futures[future], completed, flush=True)
            ok = ok and completed
    return ok


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    parser.add_argument('--cell', nargs=2)
    args = parser.parse_args()
    sys.exit(0 if (run_cell(*args.cell, args.out) if args.cell else run_queue(args.out)) else 1)
