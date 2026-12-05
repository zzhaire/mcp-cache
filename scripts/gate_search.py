import sys, json, collections
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent)); sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import gate_eval as g
from ours.publication import reasked, asks_recheck, choose_prefetch
MAIN=('gain_handoff','gain_revisit','auth_expiry','auth_revoked')
EXT=('external_slow','external_change','external_volatile')
val={c['case_id'] for c in json.load(open('data/validate-efficiency-cases.json'))['cases']}

def make(renew_mode='reasked', max_ahead=3, recall_max=1, skip_seen=True, learned=frozenset()):
    def gate(ep, is_valid):
        hist,text,t=ep['history'],ep['text'],ep['turn']
        r=set(reasked(hist,text,t))
        if renew_mode=='recheck': r = r if asks_recheck(text) else set()
        elif renew_mode=='learned': r = {k for k in r if asks_recheck(text) or hist[k]['name'] in learned}
        elif renew_mode=='off': r=set()
        v=lambda k: is_valid(k) and k not in r
        ahead=[]
        for k in choose_prefetch(hist,text,t,v,max_ahead,follow=False,recall_limit=recall_max):
            if skip_seen and ep['seen'].get(k,t)<t and not asks_recheck(text): continue
            ahead.append(k)
        return r, ahead
    return gate

def learn_changed(eps):
    """Experience: tools whose value was seen to change between turns with no write of ours."""
    out=collections.Counter()
    for ep in eps:
        for k,ch in ep['need'].items():
            if ch and g.valid(ep['history'][k],ep): out[ep['history'][k]['name']]+=1
    return frozenset(out)

def run(eps, gates):
    for name,gt in gates:
        tot,fam=g.evaluate(eps,gt)
        print(f"  {name:28s} extra_req={tot['extra_req']:4d} saved_call={tot['saved_call']:4d} stale={tot['stale']:3d} ahead={tot['ahead']}")

train_main=list(g.episodes(g.paths_for(['results'],MAIN,exclude=val)))
val_main=[e for e in g.episodes(g.paths_for(['results'],MAIN)) if e['path'].split('/')[-3] in val]
ext=list(g.episodes(g.paths_for(['results'],EXT)))
ext_train=[e for e in ext if int(__import__('hashlib').sha256(e['path'].split('/')[-3].encode()).hexdigest(),16)%2==0]; ext_test=[e for e in ext if e not in ext_train]
learned=learn_changed(train_main+ext_train)
print('learned volatile-on-reask tools:',sorted(learned))
G=[('none',g.gate_none),('unified',make()),('renew=recheck',make('recheck')),('renew=learned',make('learned',learned=learned)),
   ('renew=off',make('off')),('learned,ahead<=1',make('learned',max_ahead=1,learned=learned)),
   ('learned,recall0',make('learned',recall_max=0,learned=learned)),('learned,no skip_seen',make('learned',skip_seen=False,learned=learned))]
for nm,eps in (('TRAIN main (non-val)',train_main),('VAL main (24 cases)',val_main),('EXT families, held-out half',ext_test)):
    print(nm,len(eps),'decisions'); run(eps,G)

def make_online(base='reasked'):
    """Within one case: keep renewing a tool only until a re-read of it came back unchanged
    (or always when the user asks to check again)."""
    state={'path':None,'unchanged':set(),'changed':set()}
    inner=make('off')
    def gate(ep,is_valid):
        if ep['path']!=state['path']:
            state.update(path=ep['path'],unchanged=set(),changed=set())
        hist,text,t=ep['history'],ep['text'],ep['turn']
        r={k for k in reasked(hist,text,t) if asks_recheck(text) or hist[k]['name'] not in state['unchanged'] or hist[k]['name'] in state['changed']}
        v=lambda k: is_valid(k) and k not in r
        ahead=[k for k in choose_prefetch(hist,text,t,v,3,follow=False,recall_limit=1)
               if not (ep['seen'].get(k,t)<t and not asks_recheck(text))]
        # observe this turn's outcomes (known after the turn)
        for k,ch in ep['need'].items():
            (state['changed'] if ch else state['unchanged']).add(hist[k]['name'])
        return r,ahead
    return gate
print('--- within-case online renew')
for nm,eps in (('TRAIN',train_main),('VAL',val_main),('EXT',ext_test)):
    print(nm); run(eps,[('online-renew',make_online()),('renew=recheck',make('recheck'))])
