"""Adaptive M1 catalog. Rankings decide visibility only, never authorization."""
import hashlib, threading, collections
from pathlib import Path
from functools import lru_cache
import numpy as np
from related_work.gateway.retrieval import QUERY_INSTRUCTION

_lock=threading.Lock()
@lru_cache(maxsize=1)
def cache():
    file=Path(__file__).resolve().parents[2]/'vectors.npz'
    if not file.exists():return {}
    with np.load(file,allow_pickle=False) as z:return dict(z)

def vectors(kind, texts):
    keys=[kind+hashlib.sha256(t.encode()).hexdigest() for t in texts]
    with _lock:
        store=cache()
        missing={k:t for k,t in zip(keys,texts) if k not in store}
        if missing:
            from related_work.models import embedder
            model=embedder()
            values=list(missing.values())
            for j in range(0,len(values),8):
                block=model.encode(values[j:j+8],QUERY_INSTRUCTION if kind=='q' else None)
                store.update(zip(list(missing)[j:j+8],block))
        return np.stack([store[k] for k in keys])

def family(name):
    if '__' in name:return name.split('__')[0]
    parts=name.split('_')
    return parts[0] if len(parts)<2 or parts[0] not in ('get','set','show','check','list','create','remove','add','toggle','update') else parts[1]

def rank(values):
    return np.argsort(np.argsort(-np.asarray(values),kind='stable'),kind='stable')+1

import json,re
from related_work.gateway.retrieval import sparse_tokens,tool_text
from rank_bm25 import BM25Okapi

def dump(x):
    return json.dumps(x,ensure_ascii=False,separators=(',',':'))

def signature(tool):
    schema=tool['parameters']
    if (not isinstance(schema,dict) or schema.get('type')!='object' or
        set(schema)-{'type','properties','required','title'}):
        return dump(tool)
    args=[]
    for key,spec in schema.get('properties',{}).items():
        if not isinstance(spec,dict):
            return dump(tool)
        param={k:v for k,v in spec.items() if k not in ('description','title')}
        value=param['type'] if set(param)=={'type'} and isinstance(param['type'],str) else dump(param)
        args.append(key+('' if key in schema.get('required',[]) else '?')+':'+value)
    return tool['name']+'('+','.join(args)+')'

def protected(tool):
    text=tool.get('description','')+' '+str(tool['parameters'])
    return bool(re.search(r'\b(?:must not|do not|destructive|irreversible|requires? confirmation|never|only if|explicit consent)\b',text,re.I))

class Catalog:
    def __init__(self,query,mode="adaptive"):
        self.mode=mode
        self.query=query
        self.tools=None
        self.recent=[]
        self.failed=set()
        self.ids=set()
        self.opened=set()
        self.hidden={}
        self.widen=False
    def record(self,name,args,result):
        if isinstance(result,dict) and 'error' in result:
            self.widen=True
            self.failed.add(name)
            return
        self.failed.discard(name)
        self.recent=([n for n in self.recent if n!=name]+[name])[-3:]
        # Only key names are retained. Do not index values or cross turn boundaries.
        self.ids|={k for item in (result if isinstance(result,list) else [result])
                  if isinstance(item,dict) for k in item if k.endswith('_id')}

    def expand(self,group):
        if not isinstance(group,str) or group not in self.hidden:
            return {'error':'Choose a group from the catalog.'}
        names=self.hidden[group]
        self.opened.update(names)
        return {'available_next_step':names}

    def render(self,tools,contract=None,held=()):
        if not tools:return 'Available tools: []'
        if tools is not self.tools:
            self.tools=tools
            docs=[tool_text(t) for t in tools]
            self.full=[dump(t) for t in tools]
            self.short=[signature(t) for t in tools]
            self.must={t['name'] for t in tools if protected(t) or
                       re.search(r'(?:^|_)(?:login|logout|auth|authenticate|passwords|profile|status)(?:_|$)',t['name'])}
            sparse=BM25Okapi([sparse_tokens(t) or ['_'] for t in docs],k1=1.2,b=.75)
            bm=sparse.get_scores(sparse_tokens(self.query))
            dense=vectors('d',docs)@vectors('q',[self.query])[0]
            self.scores=1/(20+rank(dense))+np.where(bm>0,1/(20+rank(bm)),0)
            self.clear=(max(bm)>0 and np.argmax(bm)==np.argmax(dense)
                        and max(dense)>.45 and len(sparse_tokens(self.query))<=16)
        scores=self.scores.copy()
        for j,t in enumerate(tools):
            if set(t['parameters'].get('required',[])) & self.ids:scores[j]+=.035
        order=np.argsort(-scores,kind='stable')
        narrow=self.clear and not self.widen
        # Allocate optional detail separately from mandatory constraints.
        full=self.must|self.failed
        visible=full|set(self.recent)|self.opened|{tools[j]['name'] for j in order[:12 if narrow else 24]}
        # One-hop identifier dependencies. Expose lookup signatures for
        # required keys and consumers for keys observed during this turn.
        required=set()
        for j in order[:4 if narrow else 8]:
            required.update(k[:-3] for k in tools[j]['parameters'].get('required',[])
                            if k.endswith('_id') and len(k)>3)
        for t in tools:
            name=t['name']
            local=name.split('__')[-1]
            if (local.startswith(('get_', 'list_', 'find_', 'search_', 'lookup_'))
                and any('_'+entity+'_' in '_'+local+'_' for entity in required)):
                visible.add(name)
            if self.ids.intersection(t['parameters'].get('required',[])):
                visible.add(name)
        # Keep the complementary check/set or enable/disable interface visible.
        stems={n.partition('_')[2] for n in visible if n.startswith(
            ('check_', 'get_', 'set_', 'enable_', 'disable_', 'toggle_'))}
        visible.update(t['name'] for t in tools if t['name'].startswith(
            ('check_', 'get_', 'set_', 'enable_', 'disable_', 'toggle_'))
            and t['name'].partition('_')[2] in stems)
        # Keep compact interfaces of active namespaces. Do not hide the
        # sibling operations that prepare a follow-up read or write.
        active=set(re.findall(r'[a-z0-9]+',self.query.lower()))
        active.update(family(n) for n in self.recent)
        active.update(family(tools[j]['name']) for j in order[:3])
        visible.update(t['name'] for t in tools if '__' in t['name']
                       and family(t['name']).lower() in active)
        # Repeated successful and expanded tools keep their signatures.
        # Preserve safety, auth and failed schemas above the optional cap.
        budget=1300 if narrow else 2100
        for j in order[:3 if narrow else 5]:
            name=tools[j]['name']
            if name in full or name in self.recent:continue
            cost=max(0,len(self.full[j])-len(self.short[j]))
            if cost<=budget:
                full.add(name)
                budget-=cost
        if self.mode=="FullCatalog":
            full=visible={t['name'] for t in tools}
        elif self.mode=="Compact":
            visible={t['name'] for t in tools}
            full=self.must|self.failed
        elif self.mode=="Fixed":
            # Same retriever, fixed width and fixed detail budget.
            full=self.must|self.failed
            visible=full|set(self.recent)|self.opened|{tools[j]['name'] for j in order[:18]}
            budget=1700
            for j in order[:4]:
                name=tools[j]['name']
                cost=max(0,len(self.full[j])-len(self.short[j]))
                if name not in full and name not in self.recent and cost<=budget:
                    full.add(name)
                    budget-=cost
        else:assert self.mode=="adaptive"
        groups=collections.defaultdict(list)
        for t in tools:
            if t['name'] not in visible:groups[family(t['name'])].append(t['name'])
        # A singleton is more informative as a signature than as an opaque category.
        self.hidden={k:v for k,v in groups.items() if len(v)>1}
        hidden={n for ns in self.hidden.values() for n in ns}
        lines=['Available tools. Signatures: name(arg:type,optionalArg?:type). Use JSON arguments.']
        for j,t in enumerate(tools):
            if t['name'] in hidden:continue
            if contract and len(lines)==1:
                lines.append("Labels: read/write and @app for host auth_login. Host sessions are separate from tool argument credentials.")
                apps=sorted({contract.get(u['name'],{}).get('principal') for u in tools if u['name'] not in hidden and contract.get(u['name'],{}).get('principal') in held})
                if apps:lines.append("Host sessions held: "+dump(apps))
            spec=(contract or {}).get(t['name'],{})
            app=spec.get('principal')
            label=spec.get('kind','')+('@'+app if app else '')
            lines.append((label+' ' if label else '')+(self.full[j] if t['name'] in full else self.short[j]))
        if self.hidden:
            lines.append('Other tool groups (counts): '+dump({k:len(v) for k,v in self.hidden.items()})+
                         '. If needed, catalog_expand(group:string) reveals one group locally.')
        raw='Available tools: '+dump(tools)
        body='\n'.join(lines)
        if self.mode!="FullCatalog" and len(raw)<=len(body):
            self.hidden={}
            return raw
        return body
