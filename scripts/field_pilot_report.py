"""Per-run and per-target-turn outcomes. Only count completed runs in aggregates."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

TARGETS = {2,4,5}  # Historical user turns 3, 5, 6; used only by the scorer.


def report(path):
    result = json.loads(path.read_text())
    trace = path.with_name(path.name.replace('.result.json','.jsonl'))
    outputs = []
    turn = 0
    stats = defaultdict(Counter)
    prior = set()
    by_turn = defaultdict(set)
    for line in trace.open():
        event = json.loads(line)
        params = event.get('request',{}).get('params',{})
        if params.get('name') == 'lab_advance':
            new_turn = params['arguments']['turn']
            if new_turn != turn:
                prior.update(by_turn[turn])
            turn = new_turn
        current = stats[turn]
        if event['kind'] == 'model':
            for item in event['events']:
                if item['type'] == 'turn.completed':
                    usage = item['usage']
                    current['tokens'] += usage['input_tokens'] + usage['output_tokens']
                    current['decisions'] += 1
        elif event['kind'] == 'action' and event['name'] == 'spotify__show_song':
            song = event['arguments'].get('song_id')
            current['song_calls'] += 1
            if song in prior:
                current['cross_turn_song_rereads'] += 1
            if isinstance(event['result'],dict) and 'song_id' in event['result']:
                by_turn[turn].add(song)
    overlay = result.get('oracle',{}).get('overlay',{})
    for t in sorted(TARGETS):
        checks = [c for c in overlay.get('checks',[]) if c['check'].startswith(f'answer turn {t} ')]
        values = {k:stats[t][k] for k in ('tokens','decisions','song_calls','cross_turn_song_rereads')}
        obs = [e for e in result.get('read_observation',{}).get('events',[]) if
               e['turn']==t and e['tool']=='spotify__show_song']
        outputs.append(dict(turn=t,fields_ok=sum(c['ok'] for c in checks),fields=len(checks),
                            song_m2_hits=sum(bool(e.get('m2_hit')) for e in obs),
                            backend_song_requests=sum(e.get('server_requests',0) for e in obs),**values))
    if result['status']=='completed':
        assert sum(s['tokens'] for s in stats.values()) == result['input_tokens']+result['output_tokens']
    return {'arm':path.parent.name,'repeat':path.parent.parent.name,'model':result['model'],
            'code_sha256':result.get('code_sha256'),'policy_sha256':result.get('policy_sha256'),
            'status':result['status'],'error':result.get('error'),'original_success':result.get('task_success'),
            'overlay_ok':overlay.get('answers_ok'),'overlay_fields':overlay.get('answers'),
            'total_tokens':result['input_tokens']+result['output_tokens'],'mcp_requests':result.get('mcp_requests'),
            'turns':outputs}


def main(root):
    rows = [report(p) for p in sorted(root.glob('r*/*/*.result.json'))]
    (root/'paired-results.json').write_text(json.dumps(rows,indent=2))
    for r in rows:
        turns = r['turns']
        print(r['repeat'],r['arm'],r['status'],'rereads',sum(t['cross_turn_song_rereads'] for t in turns),
              'hits',sum(t['song_m2_hits'] for t in turns),'decisions',sum(t['decisions'] for t in turns),
              'fields',sum(t['fields_ok'] for t in turns),'/',sum(t['fields'] for t in turns),
              'target tokens',sum(t['tokens'] for t in turns),'total',r['total_tokens'])
    return rows


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    main(parser.parse_args().root)
