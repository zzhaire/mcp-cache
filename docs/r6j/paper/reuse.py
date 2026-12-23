"""Render from counts.csv with Python, Matplotlib and Pillow."""
import csv
from pathlib import Path
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.patches import Patch
from PIL import Image, ImageOps
root=Path(__file__).resolve().parent
with (root/'counts.csv').open(newline='',encoding='utf8') as file:
    rows=list(csv.DictReader(file))
ink,blue,light,edge,rule='#16324A','#006D9C','#BFE6DD','#72B7AB','#D2DFE6'
mpl.rcParams.update({'font.family':'DejaVu Sans','font.size':8,'text.color':ink,'xtick.color':ink,
                     'pdf.fonttype':42,'svg.fonttype':'none','hatch.linewidth':.48,'savefig.bbox':None})
fig=plt.figure(figsize=(6.55,2.08),dpi=175,facecolor='white')
a=fig.add_axes([.158,.156,.385,.609])
b=fig.add_axes([.606,.156,.263,.609])
for ax,title,ticks,limit in [(a,'(a)  Avoidable reads',[0,250,500,750,1000],1030),
                           (b,'(b)  Explicit rechecks',[0,25,50,75,100],100)]:
    ax.set(xlim=(0,limit),ylim=(3.49,-.49),yticks=[])
    ax.set_xticks(ticks,[f'{x:,}' if ax is a else f'{x}%' for x in ticks])
    ax.tick_params(axis='x',length=0,pad=4,labelsize=7.4)
    ax.spines[:].set_visible(False)
    ax.grid(axis='x',color=rule,linewidth=.48,zorder=0)
    ax.set_axisbelow(True)
    ax.text(0,1.265,title,fontsize=9.4,weight='bold',transform=ax.transAxes,va='center')
a.legend(handles=[Patch(fc=blue,label='Forwarded'),Patch(fc=light,ec=edge,hatch='////',lw=.4,label='Served locally')],
         loc='center left',bbox_to_anchor=(0,1.102),frameon=False,ncol=2,handlelength=1.4,handletextpad=.5,
         columnspacing=1.4,borderaxespad=0,borderpad=0,fontsize=7.7)
b.text(0,1.102,'Turns with a successful remote read',fontsize=7.7,transform=b.transAxes,va='center')
for i,row in enumerate(rows):
    remote,local,total,success,turns=[int(row[k]) for k in ('remote_reads','local_replies','avoidable_reads','remote_turns','recheck_turns')]
    assert total==remote+local and 0<=success<=turns
    pct=100*success/turns
    a.text(-.039,i,row['method'],ha='right',va='center',weight='bold' if i==3 else 'normal',transform=a.get_yaxis_transform(),fontsize=7.8)
    a.barh(i,remote,.636,color=blue,lw=0)
    a.text(remote/2,i,f'{remote:,}',color='white',ha='center',va='center',weight='bold',fontsize=7.8)
    if local:
        a.barh(i,local,.636,left=remote,color=light,edgecolor=edge,hatch='////',lw=.45)
        a.text(remote+local/2,i,f'{local:,}',ha='center',va='center',weight='bold',fontsize=7.8,bbox=dict(fc=light,ec='none',pad=.5))
    b.barh(i,100,.636,color='#ECF2F5',lw=0)
    b.barh(i,pct,.636,color=blue,lw=0)
    label='100%' if success==turns else f'{pct:.1f}%'
    b.text(pct-4 if pct>40 else pct+4,i,label,color='white' if pct>40 else ink,ha='right' if pct>40 else 'left',va='center',weight='bold',fontsize=7.8)
    b.text(1.39,i,f'{success}/{turns}',ha='right',va='center',fontsize=8,transform=b.get_yaxis_transform())
for ext in ('pdf','svg','png'):
    fig.savefig(root/f'reuse.{ext}',dpi=450)
fig.savefig(root/'preview.png',dpi=175)
ImageOps.grayscale(Image.open(root/'preview.png')).save(root/'gray.png')
