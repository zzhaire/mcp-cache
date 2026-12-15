"""Summarize observed model read calls, keeping code/policy/model groups separate."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from exp_core.lab.evaluation import delivery_counts, summarize


def label(row):
    policy = row.get('policy') or {}
    if policy.get('arm') != 'ours' and row.get('method') != 'ours':
        return row.get('method') or policy.get('arm', 'unknown')
    if 'M2' in policy.get('disabled_modules', []):
        return 'no_m2'
    scheduler = policy.get('scheduler') or {}
    publish = scheduler.get('publish') or {}
    if publish.get('disclose_all'):
        return 'all_full'
    if scheduler and publish.get('focus') == 'all':
        return 'all_budgeted'
    return 'selective' if scheduler else row.get('method', 'unknown')


def summarize_group(rows):
    observed = [r for r in rows if r.get('read_observation') is not None]
    events = [e for r in observed for e in r['read_observation']['events']]
    repeats = [e for e in events if e['repeat']]
    # These overlapping conditions are descriptive, not inferred causes.
    conditions = {key: sum(e.get(key) is True for e in repeats) for key in
                  ('same_decision_repeat', 'explicit_recheck', 'tool_result_visible',
                   'published', 'history_compacted', 'cross_agent', 'cross_task',
                   'previous_failed', 'server_value_changed', 'm2_hit')}
    reasons = Counter(e["repeat_reason"] for e in repeats if "repeat_reason" in e)
    complete = bool(rows) and all((r.get("read_observation") or {}).get("schema_version") == 2
                                  and r.get("status") == "completed" for r in rows)
    audit_rows = []
    for row in rows:
        overlay = (row.get('oracle') or {}).get('overlay') or {}
        audit_rows.append({'ok': row.get('status') == 'completed' and not row.get('budget_exhausted'),
                           'answer_accuracy_measured': not row.get('budget_exhausted', False)
                           and row.get('answer_accuracy_measured', row.get('model') != 'simulated'),
                           'answers': overlay.get('answers'), 'answers_ok': overlay.get('answers_ok'),
                           **delivery_counts(row)})
    return {'runs': len(rows), 'observed_runs': len(observed),
            'observation_missing_runs': len(rows) - len(observed),
            'read_calls': len(events) if observed else None,
            'repeat_read_calls': len(repeats) if observed else None,
            'repeat_read_rate': len(repeats) / len(events) if events else None,
            'repeat_server_requests': sum(e['server_requests'] for e in repeats) if observed else None,
            'repeat_counts': dict(reasons) if complete else None,
            'verified_repeat_reads': reasons["verified"] if complete else None,
            'avoidable_repeat_reads': reasons["verified"] if complete and not reasons["unknown"] else None,
            'repeat_conditions_overlapping': conditions if observed else None,
            'repeat_truth_status': dict(Counter(e['truth_status'] for e in repeats)),
            'repeat_by_tool': dict(Counter(e['tool'] for e in repeats)),
            'audit_and_answers': summarize(audit_rows)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('roots', nargs='+', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    groups = defaultdict(list)
    seen = set()
    for root in args.roots:
        for path in sorted(root.rglob('*.result.json')):
            if path.resolve() in seen:
                continue
            seen.add(path.resolve())
            row = json.loads(path.read_text())
            key = (row.get('code_sha256'), row.get('model'), label(row), row.get('policy_sha256'))
            groups[key].append(row)
    output = {'schema_version': 2,
              'denominator': 'model-issued read calls, not opportunities to answer without a call',
              'conditions_are_overlapping_not_causal': True, 'groups': []}
    for (code, model, arm, policy), rows in sorted(groups.items(), key=lambda item: str(item[0])):
        families = defaultdict(list)
        for row in rows:
            families[row.get('scenario') or 'unknown'].append(row)
        summary = {'code_sha256': code, 'model': model, 'arm': arm, 'policy_sha256': policy,
                   **summarize_group(rows),
                   'by_family': {f: summarize_group(rs) for f, rs in families.items()}}
        output['groups'].append(summary)
        print(f"{arm} / {model}: {summary['repeat_read_calls']}/{summary['read_calls']} "
              f"repeated reads, {summary['observed_runs']}/{summary['runs']} observed runs")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n')
    return 0 if groups else 1


if __name__ == '__main__':
    raise SystemExit(main())
