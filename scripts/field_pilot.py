"""Spotify development pilot. Run one independent whole task per arm and repeat."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from exp_core import runner
from exp_core.lab.budget import REFERENCE
from ours import publication as pub

TASK = 'recon-appworld-c901732_2-gain_pipeline'
ATTRIBUTES = {'play count': 'play_count', 'duration': 'duration', 'like count': 'like_count'}


def select_fields(runtime, scope, budget, shown, visible, limit, **options):
    base = pub.collect_replacements(runtime, scope, budget, shown, visible, limit, **options)
    question = options.get('question') or ''
    wanted = {}
    for clause in question.lower().split(';'):
        fields = {key for phrase, key in ATTRIBUTES.items() if phrase in clause}
        for kind, title in re.findall(r'(playlist|album) "([^"]+)"', clause):
            wanted.setdefault((kind, title), set()).update(fields)
    if not wanted or not all(wanted.values()):
        return base
    # Use the ordinary in-scope, publishable cache iterator. Read result values
    # are redacted by the normal full collector before projection.
    items, _, ids = pub.collect_replacements(runtime, scope, budget, set(), visible, limit,
                                              disclose_all=True)
    catalog = list(zip(ids, items))
    members = {}
    parents = []
    for ident, item in catalog:
        kind = {'spotify__search_playlists': 'playlist', 'spotify__show_album_library': 'album'}.get(item['call'])
        rows = item.get('values')
        if not kind or not isinstance(rows, list):
            continue
        matched = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = (kind, str(row.get('title', '')).lower())
            if key not in wanted or not isinstance(row.get('song_ids'), list):
                continue
            # Preserve all matching owners for an ambiguous name. Never guess.
            matched.append({k: row[k] for k in (kind+'_id', 'title', 'owner', 'song_ids') if k in row})
            for song in row['song_ids']:
                members.setdefault(song, set()).update(wanted[key])
        if matched and ident not in shown:
            parents.append((ident, {**item, 'values': {'matching_records': matched, '_omitted': ['other records and fields']}}))
    if not members:
        return base
    songs = []
    for ident, item in catalog:
        if ident in shown or item['call'] != 'spotify__show_song':
            continue
        fields = members.get(item['arguments'].get('song_id'))
        if fields:
            value = item['values']
            if isinstance(value, dict):
                keep = {'song_id','title'} | fields
                songs.append((ident, {**item,'values': {**{k:v for k,v in value.items() if k in keep},
                                                       '_omitted': sorted(set(value)-keep)}}))
    if not songs:
        return base
    # Keep the integrity of the membership information ahead of the song rows.
    projected_ids = {identity for identity, _ in parents + songs}
    chosen = {}; used = 0
    for ident, item in parents + songs + list(zip(base[2], base[0])):
        if ident in chosen or len(chosen) >= limit:
            continue
        size = len(json.dumps(item).encode())
        if size <= budget - used and (ident not in projected_ids or
                len(json.dumps(item['values']).encode()) <= options['full_max_bytes']):
            chosen[ident] = item
            used += size
    return list(chosen.values()), used, list(chosen)


def live(arm, repeat, out):
    directory = out / ('r'+str(repeat)) / arm
    directory.mkdir(parents=True, exist_ok=False)
    sched = {'base':'unified_team','overrides':{'publish':{'budget_bytes':8192}}}
    if arm in ('all_budgeted','all_full'):
        sched['overrides']['publish']['focus'] = 'all'
    if arm == 'all_full':
        sched['overrides']['publish']['disclose_all'] = True
    selector = select_fields if arm == 'projected' else pub.collect_replacements
    def measured(runtime, scope, budget, shown, visible, limit, **kw):
        items, used, ids = selector(runtime, scope, budget, shown, visible, limit, **kw)
        return items, used, ids
    original_generate = runner.generate
    def observed(model, context, trace, **kw):
        messages = json.loads(context.rsplit('Conversation:\n',1)[1])
        block = next((m['content'] for m in reversed(messages) if m['role']=='runtime'), '')
        published = []
        if pub.REPLACEMENTS_PREFACE in block:
            published = json.JSONDecoder().raw_decode(block.split(pub.REPLACEMENTS_PREFACE,1)[1])[0]
        songs = {str(i['arguments'].get('song_id')):sorted(i['values']) if isinstance(i.get('values'),dict)
                 else 'history_reference' for i in published if i['call']=='spotify__show_song'}
        with (directory/'visible.jsonl').open('a') as f:
            print(json.dumps({'question_hash':hashlib.sha256(next(m['content'] for m in reversed(messages) if m['role']=='user').encode()).hexdigest(),
                              'published_song_fields':songs,'published_items':len(published),
                              'block_bytes':len(block.encode())}),file=f)
        return original_generate(model,context,trace,**kw)
    row_options = {'observe_reads':True,'repair_cli_arguments':True,'disclosure_trial':arm,
                   'pilot_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    with patch.object(runner,'collect_replacements',measured),patch.object(runner,'generate',observed):
        r=runner.run_task('lab',TASK,'claude-haiku-5-5','ours',directory,max_steps=REFERENCE,
                          policy={'scheduler':sched},delay_ms=20,jitter_ms=5,seed=20261116,
                          case_id=TASK,scenario='gain_pipeline',case_split='dev',lab_options=row_options)
    print(arm,repeat,r['status'],r.get('error',''),flush=True)
    return r['status']=='completed'


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('arm',choices=['selective','projected','all_budgeted','all_full'])
    p.add_argument('repeat',type=int)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    sys.exit(0 if live(args.arm,args.repeat,args.out) else 1)
