import csv
from pathlib import Path
here=Path(__file__).resolve().parent
def read(name):
    with (here/'replay'/name).open(newline='') as f:
        return list(csv.DictReader(f))
cases, turns = read('cases.csv'),read('recheck.csv')
totals={r['arm']:r for r in read('summary.csv')}
cohort={r['case'] for r in cases}
with (here.parent/'main/supplement-verified.csv').open(newline='') as source:
    assert cohort == {r['case'] for r in csv.DictReader(source) if r['arm']=='R6-J'}
assert len(cohort)==294 and len(cases)==1176
assert len(turns)==len({(r['case'],r['turn']) for r in turns})==29
assert all(r['case'] in cohort for r in turns)
out=[]
for arm,label in zip(['B0','B0-P','Full Static Cache','R6-J'],['B0 · Bare','B0-P · Prompt','Full Static Cache','MCP-Cache']):
    subset=[r for r in cases if r['arm']==arm]
    assert len(subset)==294 and {r['case'] for r in subset}==cohort
    assert all(int(r['hits'])+int(r['forwarded'])==int(r['verified']) for r in subset)
    for key in ['reads','repeat','verified','recheck','unknown','visible','local','replay','cross_invisible']:
        assert sum(int(r[key]) for r in subset)==int(totals[arm][key]), (arm,key)
    assert all(int(r['verified'])+int(r['unknown'])+int(r['recheck'])==int(r['repeat']) for r in subset)
    counts={k:sum(int(r[k]) for r in subset) for k in ['forwarded','hits','verified']}
    assert all(v==int(totals[arm][k]) for k,v in counts.items())
    out.append(dict(method=label, tasks=len(subset),remote_reads=counts['forwarded'],local_replies=counts['hits'],avoidable_reads=counts['verified'],
                    remote_turns=sum(int(r[arm])>0 for r in turns), recheck_turns=len(turns)))
skipped=[r for r in turns if int(r['Full Static Cache'])==0]
assert len(skipped)==24 and all(int(r['Full Static Cache hits'])>0 for r in skipped)
assert sum(int(r['Full Static Cache hits']) for r in skipped)==26
with (here/'counts.csv').open('w',newline='',encoding='utf8') as f:
    w=csv.DictWriter(f,fieldnames=out[0],lineterminator='\n')
    w.writeheader()
    w.writerows(out)
