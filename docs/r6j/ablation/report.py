from pathlib import Path
import csv,collections,json,sys
import numpy as np
d=Path(__file__).resolve().parent
lock=json.loads((d/'lock.json').read_text())
rows=list(csv.DictReader(open(d/'verified.csv')))
arms=list(lock['policies'])
g={a:{x['case']:x for x in rows if x['arm']==a}for a in arms}
keys=['asked','correct','supplement','remote','inputs','outputs','reason','total','reads','hits','remote_reads','bytes','expand','catalog','repeats','login','write','missing','added','op_errors','read_published','M1_hits','M3_hits','holds','fail_hits','unknown_repeat','mdl']
def save(f,data):
 with (d/f).open('w') as fp:
  w=csv.DictWriter(fp,lineterminator="\n",fieldnames=list(data[0]));w.writeheader();w.writerows(data)
def summer(group,ids):
 z={k:sum(int(group[t][k] or 0)for t in ids)for k in keys}
 z['n']=len(ids);z['unscored']=sum(group[t]['status']!='completed'for t in ids)
 z['write_mismatch']=sum(int(group[t]['missing']or 0)+int(group[t]['added']or 0)>0 for t in ids)
 z['acc']=100*z['correct']/z['asked'];z['supp']=100*z['supplement']/z['asked']
 return z
def fmt(v):return f'{v:,.2f}'
def ratio(v):return f'{v:+,.2f}'
stats=[];results=[];ci=[]
def boot(label,coefs,ids):
 ids=sorted(ids)
 def group(t):
  r=g['Ours'][t];return (r['source'],r['origin'])
 blocks=sorted(set(map(group,ids)))
 rng=np.random.default_rng(20261116)
 w=np.ones((10001,len(blocks)),dtype=np.int64)
 for src in sorted({s for s,i in blocks}):
  ix=[i for i,x in enumerate(blocks)if x[0]==src]
  w[1:,ix]=rng.multinomial(len(ix),np.full(len(ix),1/len(ix)),10000)
 z=np.zeros((len(blocks),9),dtype=np.int64)
 for t in ids:
  row=z[blocks.index(group(t))]
  row[0]+=1;row[1]+=int(g['Ours'][t]['asked'])
  for a,c in coefs.items():
   x=g[a][t];assert x['asked']==g['Ours'][t]['asked']
   for j,k in enumerate(['remote','total','correct','supplement','reads','remote_reads','inputs']):row[2+j]+=int(x[k])*c
 v=w@z;res=dict(contrast=label,n=len(ids),tasks=len(blocks))
 for j,k in enumerate(['remote','total','acc','supp','reads','remote_reads','inputs']):
  dd=v[:,2+j]*100/v[:,1] if k in ('acc','supp')else v[:,2+j]/v[:,0]
  res[k]=dd[0];res[k+'_lo'],res[k+'_hi']=np.percentile(dd[1:],[2.5,97.5])
 ci.append(res)
if '--partial' in sys.argv:
 ids=set.intersection(*(set(g[a])for a in arms[:8]))
 print('paired',len(ids),'per arm',[(a,len(g[a]))for a in arms])
 if ids:
  for a in arms[:8]:
   z=summer(g[a],ids);print(a,*[z[k]for k in ['remote','total','correct','supplement','asked','hits','read_published']])
 sys.exit()
assert len(rows)==864 and set((r['case'],r['arm'])for r in rows)==set(map(tuple,lock['jobs']))
for a in arms:
 group=g[a];ids=set(group);n=len(ids)
 assert n==(24 if a.startswith('NoM')else 96)
 z=summer(group,ids);stats.append(dict(arm=a,**z))
 r=dict(arm=a,**{k:fmt(z[k]/n)for k in ('remote','total','reads','hits','remote_reads','bytes','expand')},acc=fmt(z['acc'])+'%',supp=fmt(z['supp'])+'%',dr='',dt='',da='',special='')
 if a!='Ours':boot(a+' - Ours',{a:1,'Ours':-1},ids)
 if a.startswith('NoM'):
  assert all(x['module']==a[2:]for x in group.values())
  base=summer(g['Ours'],ids)
  metric=dict(NoM1='catalog',NoM2='repeats',NoM3='login',NoM4='write')[a]
  r.update(dr=ratio((z['remote']-base['remote'])/n),dt=ratio((z['total']-base['total'])/n),da=ratio(z['acc']-base['acc']),special=f"{base[metric]} → {z[metric]}")
  stats.append(dict(arm='Ours-'+a[2:],**base))
 results.append(r)
boot('interaction',dict(Ours=1,CacheOnly=-1,DiscloseOnly=-1,Neither=1),set(g['Ours']))
save('results.csv',results);save('totals.csv',stats);save('ci.csv',ci)
print((d/'results.csv').read_text())
for r in ci:print(r['contrast'],*[round(r[k],2) for k in ['remote','remote_lo','remote_hi','total','total_lo','total_hi','acc','supp']])
