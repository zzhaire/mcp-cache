"""Compare the legacy and exact-unwrap adapter on saved model outputs."""
import json
from collections import Counter
from pathlib import Path

from exp_core.model import SCHEMA, normalize_claude


def main():
    totals = Counter()
    changes = []
    for path in sorted(Path('results/smoke-v3-exp1').rglob('*.result.json')):
        run = json.loads(path.read_text())
        if run['method'] not in ('ours','bare'):
            continue
        totals['runs'] += 1
        schemas = {}
        turn = 0
        for n, line in enumerate(path.with_name(path.name.replace('.result.json','.jsonl')).open(),1):
            record = json.loads(line)
            params = record.get('request',{}).get('params',{})
            if params.get('name') == 'lab_list_tools':
                listing = json.loads(record['response']['result']['content'][0]['text'])
                schemas = {t['name']:t['parameters'] for t in listing['tools']}
            if params.get('name') == 'lab_advance':
                turn = params['arguments']['turn']
            if record['kind'] != 'model':
                continue
            totals['decisions'] += 1
            raw = record['raw_events']
            before, usage, _ = normalize_claude(raw, SCHEMA)
            after, newusage, _ = normalize_claude(raw, SCHEMA, schemas)
            assert usage == newusage
            if before != after:
                old, new = [json.loads(events[0]['item']['text'])['calls'] for events in (before,after)]
                assert [c['name'] for c in old] == [c['name'] for c in new]
                totals['changed_'+run['method']] += 1
                changes.append({'case':run['case_id'],'arm':run['method'],'turn':turn,
                                'tools':[c['name'] for c in new],'line':n})
    return {'totals':dict(totals),'changes':changes}

if __name__ == '__main__':
    print(json.dumps(main(),indent=2))
