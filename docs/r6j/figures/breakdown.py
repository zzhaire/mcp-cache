from pathlib import Path
import os,sys
os.chdir(Path(__file__).parent)
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from PIL import Image,ImageOps
plt.style.use("default")
plt.rcParams.update({'font.family':'DejaVu Sans','pdf.fonttype':42,'svg.fonttype':'none','axes.grid':False,'text.usetex':False,'savefig.bbox':None,'axes.spines.top':False,'axes.spines.right':False})
from matplotlib.patches import Patch
from pypdf import PdfReader
t=pd.read_csv('breakdown.csv',index_col=0)
assert (t.input+t.reasoning+t.other==t.total).all()
assert (t.forwarded+t.local+t.failed==t.reads)[t.reads.notna()].all()
assert (t.forwarded+t.extra==t.remote)[t.remote.notna()].all()
f=plt.figure(figsize=(6.6,4.17),dpi=160)
navy='#16324A';blue='#337EA6';orange='#E19B35';purple='#694C88';green='#168375'
def text(x,y,s,**kw):
 f.text(x,y,s,va='center',color=kw.pop('color',navy),fontsize=kw.pop('size',8),**kw)
for i,(keys,names,fields,colors,legend,headers,cols,limit,ticks,title) in enumerate([
 (['FullCatalog','Compact','Fixed','Ours'],['Full catalog','All short signatures','Fixed top 18','Ours (R6-J)'],['input','reasoning','other'],[blue,orange,purple],['Input','Reasoning','Other output'],['Tokens','Saved'],[.868,.992],160000,[0,40000,80000,120000,160000],'(a)  Tokens per case'),
 (['Neither','DiscloseOnly','CacheOnly','FullState','Ours'],['Neither','Disclosure only*','Local replies only','Full disclosure + replies*','Ours (R6-J)'],['forwarded','local','failed'],[blue,green,purple],['Forwarded','Local reply','Failed*'],['Reads','Retries','Remote'],[.803,.893,.992],1600,[0,400,800,1200,1600],'(b)  Reads across 96 cases')]):
 top=[.835,.365][i];h=.061; n=len(keys); x=.255; width=[.47,.44][i]
 ax=f.add_axes([x,top-h*n,width,h*n])
 ax.set(xlim=(0,limit),ylim=(n-.5,-.5),yticks=[],xticks=ticks)
 ax.set_xticklabels([f'{v//1000}k' if i==0 and v else f'{v:,}' for v in ticks])
 ax.tick_params(length=0,labelsize=7.3,colors=navy,pad=3,top=False)
 for sp in ax.spines.values():sp.set_visible(False)
 for v in ticks:ax.axvline(v,color='#D4DFE6',lw=.55,zorder=-3)
 text(.008,top+.114,title,size=9.6,weight='bold')
 for v,label in zip(cols,headers):text(v,top+.036,label,size=7.6,ha='right',weight='bold')
 handles=[Patch(facecolor=c,label=l,hatch=['','////','...'][k],edgecolor='white',lw=0) for k,(c,l) in enumerate(zip(colors,legend))]
 f.legend(handles=handles,loc='center left',bbox_to_anchor=(x-.011,top+.039),frameon=False,ncol=3,fontsize=7.4,handlelength=1.23,handletextpad=.4,columnspacing=.95,labelcolor=navy)
 for j,(key,label) in enumerate(zip(keys,names)):
  row=t.loc[key];y=top-h*(j+.5); b=key=='Ours'; weight='bold' if b else 'normal'
  text(x-.013,y,label,ha='right',weight=weight,size=7.8)
  left=0
  for k,field in enumerate(fields):
   val=row[field]/(1 if i else 96)
   ax.barh(j,val,height=.61,left=left,color=colors[k],edgecolor='white',lw=0,hatch=['','////','...'][k])
   if i and val>0 and k!=2:ax.text(left+val/2,j,f'{val:,.0f}',ha='center',va='center',color='white',fontsize=7.2,weight='bold',bbox=dict(facecolor=colors[k],pad=.3,edgecolor='none'))
   left+=val
  values=([f'{row.total/96:,.0f}','—' if not j else f'{1-row.total/t.loc["FullCatalog","total"]:.1%}'] if not i else [f'{row.reads:,.0f}',str(int(row.extra)),f'{row.remote:,.0f}'])
  for v,s in zip(cols,values):text(v,y,s,ha='right',weight=weight)
f.savefig('ablation-preview.png',dpi=160)

for ext in ['pdf','svg','png']:f.savefig('ablation.'+ext,dpi=450,facecolor='white')
ImageOps.grayscale(Image.open('ablation-preview.png')).save('ablation-gray.png')
for font in PdfReader('ablation.pdf').pages[0]['/Resources']['/Font'].get_object().values():
 for face in font.get_object()['/DescendantFonts']:assert face.get_object()['/FontDescriptor']['/FontFile2'].get_data()
