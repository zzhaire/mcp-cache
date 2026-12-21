from pathlib import Path
import os,sys
os.chdir(Path(__file__).parent)
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from PIL import Image,ImageOps
plt.style.use("default")
plt.rcParams.update({'font.family':'DejaVu Sans','pdf.fonttype':42,'svg.fonttype':'none','axes.grid':False,'text.usetex':False,'savefig.bbox':None,'axes.spines.top':False,'axes.spines.right':False})
main=pd.read_csv('main-ci.csv',index_col=0).drop('R2-E')
abl=pd.read_csv('ablation-ci.csv',index_col=0).drop('interaction')
abl.index=abl.index.str.split(' - ').str[0]
def verify(file,df,ref):
 raw=pd.read_csv(file)
 assert not raw.duplicated(['case','arm']).any()
 g=raw.set_index(['arm','case'])
 for arm,r in df.iterrows():
  a=g.loc[arm];b=g.loc[ref].loc[a.index]
  assert len(a)==(294 if ref=='R6-J' else int(r.n))
  assert (a.asked==b.asked).all()
  for k in ['remote','total']:
   v=(1-b[k].sum()/a[k].sum())*100 if ref=='R6-J' else (a[k]-b[k]).mean()
   assert np.isclose(v,r[k])
  if ref=='R6-J':assert np.isclose(r.accuracy,100*(b.correct-a.correct).sum()/a.asked.sum())
if Path('../ablation/verified.csv').exists():
 verify('../main/reviewed-verified.csv',main,'R6-J')
 verify('../ablation/verified.csv',abl,'Ours')
ink='#142E43'
def plot(name,df,labels,groups,panels):
 n=len(labels);m=len(panels);h=(n+len(groups))*.223+.56
 f=plt.figure(figsize=(6.45,h),dpi=150)
 x0=.265 if groups else .198
 step=(.997-x0)/m
 ys=np.arange(n)+np.array([sum(j<=i for j in groups) for i in range(n)])
 for col,(k,ttl,lim,ticks,scale) in enumerate(panels):
  c=['#006D9C','#B24C05','#604694'][col]
  ax=f.add_axes([x0+step*col,.29/h,step-.019,1-.56/h])
  ax.set(xlim=lim,ylim=(ys[-1]+.52,-.52),xticks=ticks,yticks=[])
  ax.tick_params(axis='x',labelsize=7.6,colors=ink,length=0,pad=4,top=False)
  for sp in ax.spines.values():sp.set_visible(False)
  ax.set_title(ttl,fontsize=8.25,color=c,fontweight='bold',pad=6)
  ax.axvline(0,lw=.85,color='#637888')
  for t in ticks:
   if t:ax.axvline(t,lw=.45,color='#CDDAE2',zorder=-2)
  for j,y in enumerate(ys):
   if j in groups:
    ax.axhspan(y-1.5,y-.5,color='white',lw=0,zorder=3); ax.axhline(y-1,color='#ACC0CD',lw=.75,zorder=4)
    if not col:ax.text(-x0/step*step/(step-.019)+.012,y-1,groups[j],transform=ax.get_yaxis_transform(),va='center',color=ink,fontsize=8.0,fontweight='bold',clip_on=False,zorder=8)
   if j%2==0:ax.axhspan(y-.49,y+.49,color='#F1F5F8',zorder=-3,lw=0)
   if not col:ax.text(-.04,y,labels[j],transform=ax.get_yaxis_transform(),va='center',ha='right',fontsize=8,color=ink)
   r=df.iloc[j];v,lo,hi=[r[k+t]/scale for t in ('','_lo','_hi')]
   assert lo<=v<=hi
   ax.plot([lo,hi],[y,y],color=c,lw=1.35,solid_capstyle='round')
   ax.plot(v,y,marker=['o','s','D'][col],ms=5.3,color=c,mec='white',mew=.55)
  ax.spines['bottom'].set_visible(True);ax.spines['bottom'].set_color('#ADBDC7')
 f.savefig(name+'-preview.png',dpi=155)

 for ext in ['pdf','svg','png']:f.savefig(name+'.'+ext,dpi=450,facecolor='white')
 ImageOps.grayscale(Image.open(name+'-preview.png')).save(name+'-gray.png')

plot('main',main,['B0 · Bare','B0-P · Prompt','B1 · SDK','B3 · Gateway','B4 · Merchant','B5 · Hierarchical','Full Static Cache'],{},[
 ('remote','Requests saved (%)',(-2,45),[0,10,20,30,40],1),('total','Tokens saved (%)',(-2,45),[0,10,20,30,40],1),('accuracy','Accuracy change (pp)',(-5.5,7.5),[-4,-2,0,2,4,6],1)])
exec(Path('breakdown.py').read_text())
