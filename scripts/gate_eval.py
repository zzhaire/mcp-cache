"""Offline, counterfactual evaluator for the host's turn-start reads.

Labels come from no-cache (bare) traces: what the agent actually called in
each turn, and whether a re-read value had changed. A gate decides, at the
start of each turn t>=1, which earlier reads the host renews (stops vouching
for) and which it reads ahead. Cost model per earlier read X:

  valid  := cached and not renewed (slow/static, < TTL steps, no write to its tags)
  need   := bare agent calls X in turn t
  ahead  := host reads X ahead (only when not valid)
  extra request   : ahead and not need                       (wasted read ahead)
                    renewed, was valid, need, not ahead       (hit turned into a request)
                    renewed, was valid, ahead, value unchanged (needless re-read)
  saved call      : ahead and need                            (value in block; round proxy)
  stale           : valid, need, value changed in bare        (served old value)
"""
import ast, glob, json, sys, collections, importlib.util, re
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from exp_core.access import _expand
from ours.publication import (choose_prefetch, reasked, asks_recheck, clauses,
                              _named, _mentioned, recalls, about)

TTL_SLOW = 24
STALE = []


def load_trace(path):
    init, actions = None, []
    for line in open(path):
        e = json.loads(line)
        if e['kind'] == 'mcp' and e['request']['params'].get('name') == 'benchmark_init':
            r = e['response']['result']
            init = r.get('structuredContent') or json.loads(r['content'][0]['text'])
        elif e['kind'] == 'action':
            actions.append(e)
    return init, actions


def ident(name, args):
    return json.dumps([name, args], sort_keys=True, default=str)


def episodes(paths):
    """One record per (trace, turn>=1): history before the turn, the turn's needs."""
    for path in paths:
        init, actions = load_trace(path)
        yield from episodes_from(path, init, actions)


def episodes_from(path, init, actions):
    """Episodes of one run: ``init`` holds turns/contract/agents, ``actions``
    the calls with ``turn``, ``step``, ``name``, ``arguments``, ``result``."""
    if True:
        if not init or not init.get('turns'):
            return
        contract, turns = init['contract'], init['turns']
        agents = init.get('agents') or [None] * len(turns)
        by_turn = collections.defaultdict(list)
        for a in actions:
            by_turn[int(a['turn'])].append(a)
        history, step = {}, 0
        last_value, seen_by = {}, collections.defaultdict(dict)
        write_step = {}  # tag -> step of last write
        for t, text in enumerate(turns):
            acts = by_turn.get(t, [])
            if t >= 1:
                need = {}
                for a in acts:
                    if contract.get(a['name'], {}).get('kind') == 'read':
                        k = ident(a['name'], a['arguments'])
                        if k in history and k not in need:
                            ok = not (isinstance(a['result'], dict) and 'error' in a['result'])
                            need[k] = ok and json.dumps(a['result'], sort_keys=True, default=str) != last_value.get(k)
                yield dict(path=path, family=init.get('family'), turn=t, text=text,
                           speaker=agents[t], prev_speaker=agents[t - 1],
                           history={k: dict(v) for k, v in history.items()},
                           seen=dict(seen_by[agents[t]]), need=need, step=step,
                           write_step=dict(write_step), contract=contract)
            # advance the history with this turn's own actions
            for a in acts:
                c = contract.get(a['name'], {})
                failed = isinstance(a['result'], dict) and 'error' in a['result']
                if c.get('kind') == 'read' and not failed:
                    k = ident(a['name'], a['arguments'])
                    old = history.get(k, {})
                    history[k] = dict(name=a['name'], arguments=a['arguments'], asked=t,
                                      fetched=-9, read_step=step + int(a['step']),
                                      fresh=c.get('fresh_class'), tags=_expand(c.get('reads', []), a['arguments'] if isinstance(a['arguments'], dict) else {}), app=c.get('app'),
                                      by=agents[t],
                                      asked_with=(old.get('asked_with', []) if old.get('asked') == t
                                                  else (old.get('asked_with', []) + clauses(text))[-12:]))
                    last_value[k] = json.dumps(a['result'], sort_keys=True, default=str)
                    seen_by[agents[t]].setdefault(k, t)
                elif c.get('kind') == 'write' and not failed:
                    args = a['arguments'] if isinstance(a['arguments'], dict) else {}
                    tags = _expand(c.get('affects', []), args)
                    if len(tags) < len(c.get('affects', [])):
                        tags.append('app:' + str(c.get('app')))  # unexpanded: whole app
                    for tag in tags:
                        write_step[tag] = step + int(a['step'])
            step += 1 + max([int(a['step']) for a in acts] or [0])


def valid(rec, ep):
    if rec['fresh'] not in ('slow', 'static'):
        return False
    if rec['fresh'] == 'slow' and ep['step'] - rec['read_step'] >= TTL_SLOW:
        return False
    tags = list(rec['tags']) + ['app:' + str(rec.get('app'))]
    return not any(ep['write_step'].get(tag, -1) >= rec['read_step'] for tag in tags)


# ---- gates: (ep, valid_fn) -> (renew set, ahead list) -------------------------

def gate_none(ep, is_valid):
    return set(), []


def gate_unified(ep, is_valid, max_ahead=3, recall_max=1):
    hist, text, t = ep['history'], ep['text'], ep['turn']
    renew = set(reasked(hist, text, t))
    v = lambda k: is_valid(k) and k not in renew
    ahead = []
    for k in choose_prefetch(hist, text, t, v, max_ahead, follow=False, recall_limit=recall_max):
        if ep['seen'].get(k, t) < t and not asks_recheck(text):
            continue  # skip_seen
        ahead.append(k)
    return renew, ahead


def evaluate(eps, gate):
    tot = collections.Counter()
    fam = collections.defaultdict(collections.Counter)
    for ep in eps:
        is_valid = lambda k: valid(ep['history'][k], ep)
        renew, ahead = gate(ep, is_valid)
        ahead = set(ahead)
        c = collections.Counter()
        for k, rec in ep['history'].items():
            was_valid = is_valid(k)
            now_valid = was_valid and k not in renew
            need = k in ep['need']
            changed = ep['need'].get(k, False)
            if k in ahead and not now_valid:
                c['ahead'] += 1
                if need:
                    c['saved_call'] += 1
                else:
                    c['extra_req'] += 1
                if was_valid and not changed:
                    c['extra_req'] += need  # needless re-read of a valid, unchanged value
            elif need and was_valid and not now_valid:
                c['extra_req'] += 1  # renewed: a hit becomes a request
            if need and now_valid and changed:
                c['stale'] += 1
                STALE.append((ep['path'].split('/')[-3], ep['turn'], rec['name'], rec['arguments']))
            if need and not now_valid:
                c['need_invalid'] += 1
            c['need'] += need
        tot.update(c)
        fam[ep['family']].update(c)
    return tot, fam


def paths_for(roots, families, exclude=()):
    out = []
    for root in roots:
        for p in glob.glob(f'{root}/**/bare/*.jsonl', recursive=True):
            case = p.split('/')[-3]
            if case in exclude:
                continue
            if any(case.endswith(f) for f in families):
                try:
                    r = json.load(open(p[:-6] + '.result.json'))
                except Exception:
                    continue
                if r.get('status') == 'completed':
                    out.append(p)
    return sorted(out)


if __name__ == '__main__':
    fams = ('gain_handoff', 'gain_revisit', 'auth_expiry', 'auth_revoked')
    val = {c['case_id'] for c in json.load(open(
        'data/validate-efficiency-cases.json'))['cases']}
    root = 'results'
    split = sys.argv[1] if len(sys.argv) > 1 else 'train'
    ps = paths_for([root], fams, exclude=val if split == 'train' else ())
    if split == 'val':
        ps = [p for p in ps if p.split('/')[-3] in val]
    eps = list(episodes(ps))
    print(split, len(ps), 'traces', len(eps), 'turn decisions')
    for name, g in (('none', gate_none), ('unified', gate_unified)):
        tot, fam = evaluate(eps, g)
        print(name, dict(tot))
        for f, c in sorted(fam.items()):
            print('   ', f, dict(c))
