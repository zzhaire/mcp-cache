"""Client-side disclosure for the ACL development configuration only."""
import json
import re
from ours.publication import (REPLACEMENTS_PREFACE, _arguments, _stem, about,
                              publishable, recalls, version_of)
from exp_core.redaction import redact

_LIVE = re.compile(r"\b(?:current(?:ly)?|latest|now|today['’]s|as of now|up[- ]to[- ]date|"
                   r"again|re[- ]?check|refresh|reconfirm|once more|double[- ]check|verify|"
                   r"check (?:it |that )?(?:anew|with the server))\b|当前|最新|重查|重新|核验|再查",re.I)
_GROUP = re.compile(r"\b(?:all|every|both|each|compare|among|together|total|average|sum|"
                    r"cheapest|largest|highest|lowest|which of|those|them)\b|比较|全部|所有|合计",re.I)
_SKIP=set("get show list find read fetch look lookup tool api data check details by of for and what tell the was were from previously that this with have give".split())

def needs_refresh(text):
    return bool(_LIVE.search(text))

def terms(text):
    return {_stem(t,'v2') for t in re.findall('[a-z]{3,}',text.lower()) if t not in _SKIP}

def choose(pool, question, mode, budget=8192, limit=24, history=None):
    """pool: newest first, already validated by the scheduler, unseen, redacted."""
    if mode=='scoped':
        from ours.r7_selector import select
        return select(pool,question,'adaptive',budget,limit,history)
    if mode=='none' or not pool or needs_refresh(question):
        return []
    group=bool(_GROUP.search(question))
    if mode=='question':
        mode='full' if group else 'fixed'
    if mode=='full':
        return pool
    if mode=='fixed':
        pool=pool[:1]
    elif mode=='adaptive':
        q=terms(question)
        named,group_hits,repeats=[],[],[]
        for key,item in pool:
            args=item['arguments']
            names=terms(item['call']+' '+' '.join(args))
            history_hit=recalls(((history or {}).get(key) or {}).get('asked_with',()),question,match='v2')
            if args and any(isinstance(x,(str,float,int)) and not isinstance(x,bool) and str(x).strip()
                            for x in args.values()) and about(args,question):
                named.append((key,item))
            elif history_hit:
                repeats.append((key,item))
            elif names & q:
                group_hits.append((key,item))
        if group:
            pool=named+repeats+group_hits
        else:
            pool=named or repeats or (group_hits if len(group_hits)==1 else [])
    elif mode!='recent':
        raise ValueError(mode)
    picked=[]
    for pair in pool:
        cost=len(json.dumps(pair[1],default=str,separators=(',',':')).encode())
        size=cost+(1 if picked else 2+len(REPLACEMENTS_PREFACE.encode()))
        if size<=budget and len(picked)<limit:
            budget-=size
            picked.append(pair)
    return picked

def collect(runtime,scopes,budget,shown,visible,limit,question,history,mode,log):
    pool=[]
    for key,value in runtime.iter_valid_reads():
        scope,name,args=json.loads(key)
        if scope not in scopes or key in shown or not publishable(value) or not publishable(args):
            continue
        if visible.get(key)==version_of(value):
            continue
        pool.append((key,{'call':name,'arguments':_arguments(args),'values':redact(value)}))
    chosen=choose(pool,question,mode,budget,limit,history)
    items=[item for key,item in chosen]
    size=len((REPLACEMENTS_PREFACE+json.dumps(items,default=str,separators=(',',':'))).encode()) if items else 0
    log.append(dict(mode=mode,eligible=len(pool),selected=len(items),bytes=size,refresh=needs_refresh(question)))
    return items,size,[key for key,item in chosen]
