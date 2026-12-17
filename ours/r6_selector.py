"""Experimental ranking. Unchanged visibility, validity, and byte cap."""
from collections import defaultdict
import re
from ours import intent_cache as ic
base_choose=ic.choose

def mentioned(value,q):
    return bool(re.search(r'(?<![\w-])'+re.escape(value)+r'(?![\w-])',q))

def select(pool,question,mode,budget=8192,limit=24,history=None):
    if mode!='adaptive' or not pool or ic.needs_refresh(question):
        return base_choose(pool,question,mode,budget,limit,history)
    q=question.lower()
    words=ic.terms(q)-{'app','session','sign','before','same','user','previous','earlier',
        'conversation','app','cannot','only','after','use','work','continuing','new','task'}
    fields=defaultdict(set)
    def params(item):
        return {k:str(v).strip().lower() for k,v in item['arguments'].items()
                if isinstance(v,(str,int,float)) and not isinstance(v,bool)
                and str(v).strip() and not k.startswith('_')}
    for _,item in pool:
        for k,v in params(item).items():
            fields[(item['call'],k)].add(v)
    chosen=[]
    for key,item in pool:
        args=params(item)
        variable={k for k in args if len(fields[(item['call'],k)])>1}
        matches={k for k,v in args.items() if mentioned(v,q)}
        # Attributes shared by every candidate cannot identify a single row.
        conflict=any(k not in matches and any(mentioned(v,q) for v in fields[(item['call'],k)])
                     for k in variable)
        if conflict:continue
        names=ic.terms(item['call']+' '+' '.join(args))
        if isinstance(item['values'],dict):
            names |= ic.terms(' '.join(map(str,item['values'])))
        topic=(names-{'id','value','name','user','app','session','info','data','item','detail'}) & words
        if variable:
            relevant=bool(variable & matches) or bool(topic and ic._GROUP.search(q))
        else:
            relevant=bool(matches or topic)
        if relevant:
            chosen.append((key,item))
    return base_choose(chosen,question,'recent',budget,limit,history)
