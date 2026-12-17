"""Recompute paired development metrics from the archived item counts."""
import csv
import json
from pathlib import Path
from collections import defaultdict

here = Path(__file__).resolve().parent
manifest = json.loads((here.parents[1] / 'configs/r2e/S1-18.json').read_text())
keys = {c['task_id'] for c in manifest['cases']}
assert len(keys) == 18
arms = defaultdict(dict)
with (here / 'smoke.csv').open() as f:
    for row in csv.DictReader(f):
        arm, case = row['arm'], row['case']
        assert case not in arms[arm]
        r, i, o, t, c, n = (int(row[k]) for k in ('remote','input','output','total','correct','checked'))
        assert i + o == t and 0 <= c <= n
        arms[arm][case] = r, t, c, n
assert len(arms) == 11
for arm, runs in arms.items():
    assert set(runs) == keys
    assert all(runs[k][3] == arms['B0'][k][3] for k in keys)

def totals(arm, subset):
    return tuple(map(sum, zip(*(arms[arm][key] for key in subset))))

assert totals('R2-E', keys) == (448, 4167227, 326, 328)
for active in (keys, keys - {'recon-appworld-c901732_2-gain_pipeline'}):
    print(f'\n{len(active)} cases | requests | tokens | accuracy | R2-E savings: requests / tokens')
    er, et, _, _ = totals('R2-E', active)
    for arm in arms:
        r, t, c, n = totals(arm, active)
        print(f'{arm:18} {r:4} {t:10,} {c}/{n} {c/n:.2%} {1-er/r:+.2%} {1-et/t:+.2%}')
