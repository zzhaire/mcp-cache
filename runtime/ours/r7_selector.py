"""Resolve a separately quantified set without discarding singleton filters."""
import re
from ours.r6_selector import select as narrow
from ours import intent_cache as ic
from ours.intent_cache import choose as budgeted

def quantified_entities(question):
    entities=set()
    for clause in re.split(r'[;.!?\n]|\band\b',question.lower()):
        entities.update(ic._stem(x,'v2') for x in re.findall(
            r'\b(?:each|every|all|both)\s+(?:of\s+)?(?:(?:my|the|our|these|those)\s+)?([a-z]{3,})\b',clause))
    return entities

def identities(item):
    fields=set(item['arguments'])
    if isinstance(item['values'],dict):
        fields.update(item['values'])
    return {ic._stem(k[:-3].split('_')[-1].lower(),'v2') for k in fields
            if isinstance(k,str) and k.endswith('_id') and len(k)>3}

def select(pool,question,mode,budget=8192,limit=24,history=None):
    picked=narrow(pool,question,mode,budget,limit,history)
    if mode!='adaptive' or ic.needs_refresh(question):
        return picked
    quantifiers=quantified_entities(question)
    if not quantifiers:
        return picked
    chosen={k for k,_ in picked}
    extra=[(k,item) for k,item in pool if k not in chosen and identities(item)&quantifiers]
    return budgeted(picked+extra,question,'recent',budget,limit,history)
