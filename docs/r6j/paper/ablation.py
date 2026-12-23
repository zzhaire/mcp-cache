from pathlib import Path
import csv
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
d=Path(__file__).parent
rows=list(csv.DictReader(open(d.parent/'ablation/verified.csv')))
arms=['Ours','FullCatalog','CacheOnly','DiscloseOnly','Neither','FullState']
names=['MCP-Cache (R6-J)','Full tool catalog','No read disclosure','No local read replies','Neither read mechanism','Full read disclosure']
a={}
for arm in arms:
 g=[r for r in rows if r['arm']==arm]
 assert len(g)==96 and len({r['case'] for r in g})==96
 assert {r['case'] for r in g}=={r['case'] for r in rows if r['arm']=='Ours'}
 assert sum(int(r['asked']) for r in g)==1222
 a[arm]=[sum(int(r[k]) for r in g) for k in ['total','remote','supplement','asked']]
plt.rcParams.update({'svg.fonttype':'none','pdf.fonttype':42,'font.family':'DejaVu Sans'})
f=plt.figure(figsize=(6.55,2.35),dpi=180)
ax=f.add_axes([0,0,1,1]);ax.set(xlim=(0,100),ylim=(0,100));ax.axis('off')
ink='#132f40'; blue='#006f9f';orange='#b44b09'
def txt(x,y,s,c=ink,b=False,h='left',fs=8.2):
 ax.text(x,y,s,ha=h,va='center',color=c,fontsize=fs,weight='bold' if b else 'normal')
for x,title,c in [(1,'Configuration',ink),(32,'Total tokens',blue),(58,'Remote requests',orange),(84,'Accuracy¹',ink)]:txt(x,94,title,c,True)
ax.axhline(88,color=ink,lw=.9)
for i,k in enumerate(arms):
 y=82-i*11
 if i%2==0:ax.add_patch(Rectangle((0,y-5.35),100,10.7,color='#e3f1f5' if not i else '#f3f6f8',lw=0))
 txt(1,y,names[i],b=i==0)
 for j,(x,c) in enumerate([(32,blue),(58,orange)]):
  v=a[k][j]
  if i==0:txt(x,y,f'{v/96:,.0f} / case' if not j else f'{v/96:.2f} / case',c,True);continue
  delta=v/a['Ours'][j]-1
  ax.add_patch(Rectangle((x,y-2),delta*30,4,color=c,lw=0))
  txt(x+23,y,f'{delta:+.2%}',c,h='right')
 txt(98,y,f'{a[k][2]/a[k][3]:.2%}'+(' *' if k=='DiscloseOnly' else ''),b=not i,h='right')
ax.axhline(21,color=ink,lw=.7)
txt(1,15,'Bars show cost increases relative to R6-J on the same 96 cases. Both columns use the same scale.',fs=7.05)
txt(1,6,'¹ Supplementary review, 1,222 items.   * One malformed response scored zero on 93 items.',fs=7.05)

for ext in ['png','pdf','svg']:f.savefig(d/('ablation-supp.'+ext),dpi=180)
