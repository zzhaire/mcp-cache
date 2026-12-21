import csv,statistics
from pathlib import Path
d=Path(__file__).parent
g={}
for r in csv.DictReader(open(d/'verified.csv')):g.setdefault(r['arm'],{})[r['case']]=r
with open(d/'case-means.csv','w')as f:
 w=csv.writer(f,lineterminator="\n");w.writerow(['arm','n','case_mean_pct','paired_ours_pct','n_both_formatted','formatted_item_pct','paired_ours_item_pct','token_saving_pct','remote_saving_pct'])
 for a,b in g.items():
  o=g['Ours'];ids=[t for t in b if b[t]['status']==o[t]['status']=='completed']
  def mean(h):return round(100*statistics.mean(int(h[t]['correct'])/int(h[t]['asked']) for t in b),2)
  def total(h,k,ts):return sum(int(h[t][k])for t in ts)
  def acc(h):return round(100*total(h,'correct',ids)/total(h,'asked',ids),2)
  row=[a,len(b),mean(b),mean(o),len(ids),acc(b),acc(o),*[round(100*(1-total(o,k,b)/total(b,k,b)),2)for k in ['total','remote']]]
  print(*row);w.writerow(row)
