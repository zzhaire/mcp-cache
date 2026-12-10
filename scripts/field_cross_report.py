"""Recompute paired field-disclosure results and Claude's separate combo contrast."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import time

from field_roaming_audit import audit

ARMS = ('selective', 'projected', 'all_budgeted', 'all_full')


def result_file(path):
    return json.loads(path.read_text())


def field_metrics(path):
    r = result_file(path)
    overlay = r['oracle']['overlay']
    turns = {int(c['check'].split()[2]) for c in overlay['checks'] if c['check'].startswith('answer turn ')}
    total = r['input_tokens'] + r['output_tokens']
    followup = Counter()
    traced = 0
    turn = 0
    with path.with_name(path.name.replace('.result.json', '.jsonl')).open() as f:
        for line in f:
            event = json.loads(line)
            params = event.get('request', {}).get('params', {})
            if params.get('name') == 'lab_advance':
                turn = params['arguments']['turn']
            if event['kind'] == 'model':
                for item in event['events']:
                    if item['type'] == 'turn.completed':
                        usage = item['usage']
                        tokens = usage['input_tokens'] + usage['output_tokens']
                        traced += tokens
                        if turn in turns:
                            followup.update(target_tokens=tokens, target_decisions=1)
    if traced != total:
        raise ValueError(f'Usage mismatch at {path}')
    obs = r['read_observation']
    repeat = [e for e in obs['events'] if e['repeat'] and e['turn'] in turns]
    delivery = r['delivery']
    publication_bytes = sum(json.loads(line)['publication_bytes'] for line in
                            (path.parent / 'disclosure.jsonl').read_text().splitlines())
    roaming = list(audit(r).values())
    return dict(roaming=len(roaming),
                false_negative=sum(not c['raw_ok'] and c['offline']=='verified_correct' for c in roaming),
                false_positive=sum(c['raw_ok'] and c['offline']=='verified_wrong' for c in roaming),
                unresolved=sum(c['offline']=='unresolved' for c in roaming),
                **followup, tokens=total, decisions=r['model_calls'], requests=r['mcp_requests'],
                repeat=obs['repeat_read_calls'], target_repeat=len(repeat),
                cross_turn_repeat=sum(bool(e.get('turns_since_last_read')) for e in repeat),
                fields_ok=overlay['answers_ok'], fields=overlay['answers'],
                original=int(overlay['original_matches_reference']), pub_bytes=publication_bytes,
                stale=sum(e['kind']=='stale' for e in delivery['stale']),
                revoked=delivery['after_revocation'], audit_failed=delivery['check_failed'],
                audited=delivery['delivered_reads']+delivery['references'])


def ratio(a, b):
    return f'{100*(a/b-1):+.1f}%' if b else '—'


def add(rows):
    total = Counter()
    for row in rows:
        total.update(row)
    return total


def matched(root, arm, base, other=None):
    groups = {}
    for label, directory, method in ((arm, root, arm), (base, other or root, base)):
        for file in directory.glob('*/*/*/*.result.json'):
            r = result_file(file)
            if r['method'] == method and r['status'] == 'completed':
                key = (label, r['case_id'])
                if key in groups:
                    raise ValueError(f'Duplicate {key} under {directory}')
                groups[key] = r
    cases = {case for label, case in groups if all((a,case) in groups for a in (arm,base))}
    def summary(label):
        rs = [groups[label,c] for c in cases]
        return dict(tokens=sum(r['input_tokens']+r['output_tokens'] for r in rs),
                    decisions=sum(r['model_calls'] for r in rs), requests=sum(r['mcp_requests'] for r in rs),
                    answers=sum(r['oracle']['overlay']['answers'] for r in rs),
                    correct=sum(r['oracle']['overlay']['answers_ok'] for r in rs),
                    original=sum(r['oracle']['overlay']['original_matches_reference'] for r in rs))
    return len(cases), summary(arm), summary(base)


def refresh(root, cached):
    matrix = [tuple(c) for c in result_file(root/'matrix.json')]
    cases = list(dict.fromkeys(c[1] for c in matrix))
    rows = {}
    failed = []
    for repeat, case, arm in matrix:
        for path in (root / f'r{repeat}' / case / arm).glob('attempt-*/*.result.json'):
            if path not in cached:
                raw = result_file(path)
                cached[path] = field_metrics(path) if raw['status']=='completed' else None
            if cached[path] is None:
                failed.append(str(path.relative_to(root)))
            else:
                if (repeat,case,arm) in rows:
                    raise ValueError(f'Duplicate completion for {case} {repeat} {arm}')
                rows[repeat,case,arm] = cached[path]
    pairs = [(rep,case) for rep,case,_ in matrix if _=='projected'
             and all((rep,case,a) in rows for a in ('projected','all_full'))]
    quads = [(rep,case) for rep,case in pairs if all((rep,case,a) in rows for a in ARMS)]
    lines = ['# 字段披露与 Claude 组合实验', '',
             f'更新于 {datetime.now():%Y-%m-%d %H:%M}。本组完成 {len(rows)}/{len(matrix)} 次，字段与完整披露已配对 {len(pairs)}/15 组，四个臂齐备 {len(quads)}/15 组。保留的失败尝试有 {len(failed)} 次。','',
             '## 按字段披露相对完整披露','',
             '同一案例和重复编号配对。负值表示按字段披露用得更少。加问轮取离线判分器实际检查字段的轮次，含首次加问。重读为模型再次请求同一读取身份，含同轮和跨轮。字段分沿用原判，电信漫游布尔同义表达可能被漏判。','',
             '| 案例 | 对数 | 全程 token | 加问轮 token | 加问轮决策（字段/完整） | 加问轮重读（字段/完整） | 加问答对（字段/完整，共同分母） |',
             '|---|---:|---:|---:|---:|---:|---:|']
    for case in [*cases,None]:
        keys = [k for k in pairs if case is None or k[1]==case]
        if not keys:
            continue
        a,b = [add(rows[rep,c,arm] for rep,c in keys) for arm in ('projected','all_full')]
        label = case or '合计'
        lines.append(f"| {label} | {len(keys)} | {ratio(a['tokens'],b['tokens'])} | {ratio(a['target_tokens'],b['target_tokens'])} | {a['target_decisions']}/{b['target_decisions']} | {a['target_repeat']}/{b['target_repeat']} | {a['fields_ok']}/{b['fields_ok']}，各 {a['fields']} |")
    lines += ['', '## 四组齐备的同一批任务','',
              '| 方法 | 全程 token | 决策 | MCP 请求 | 加问答对 | 原任务严格通过 | 读取与引用审计次数 | 过时/吊销后交付/检查失败 | 读取披露字节 |',
              '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for arm in ARMS:
        a = add(rows[rep,c,arm] for rep,c in quads)
        lines.append(f"| {arm} | {a['tokens']:,} | {a['decisions']} | {a['requests']} | {a['fields_ok']}/{a['fields']} | {a['original']}/{len(quads)} | {a['audited']} | {a['stale']}/{a['revoked']}/{a['audit_failed']} | {a['pub_bytes']:,} |")
    lines += ['', '## 漫游状态评分复核','',
              '仅复核四臂齐备的案例。按答案中的线路 ID 与漫游列或显式漫游状态逐项匹配，保留原始分。未能明确绑定的项目计为待核，不能据此认定模型答错或缓存过时。','',
              '| 方法 | 布尔项 | 原判错、复核对 | 原判对、复核错 | 待核 |','|---|---:|---:|---:|---:|']
    for arm in ARMS:
        a = add(rows[rep,c,arm] for rep,c in quads)
        lines.append(f"| {arm} | {a['roaming']} | {a['false_negative']} | {a['false_positive']} | {a['unresolved']} |")
    rr = root.parent
    lines += ['', '## Claude 的组合实验','',
              '每行与相同案例的 bare 配对。组合主实验使用留出集，本组字段实验使用开发集。两批百分比的分母不同。','',
              '| 实验 | 配对数 | 总 token | 决策 | MCP 请求 | 加问答对 | 原任务严格通过 |',
              '|---|---:|---:|---:|---:|---:|---:|']
    for name,d,base in [('主实验', 'combo-final2',None),('修复凭据后的开发对照','probe-credfix','smoke-v3-rw'),
                        ('额外提示直接作答','probe-covered','smoke-v3-rw')]:
        n,a,b = matched(rr/d,'ours','bare',rr/base if base else None)
        lines.append(f"| {name} | {n} | {ratio(a['tokens'],b['tokens'])} | {ratio(a['decisions'],b['decisions'])} | {ratio(a['requests'],b['requests'])} | {a['correct']}/{a['answers']} | {a['original']}/{n} |")
    lines += ['', '## Claude 的七组开发对照','',
              '每行仅使用该方法与 bare 均正常完成的配对。旧版 ours 另有一次运行错误，已保留在原始结果中。','',
              '| 方法 | 配对数 | 总 token | 决策 | MCP 请求 | 加问答对 |','|---|---:|---:|---:|---:|']
    for method in ('ours','rw_openai','rw_fastmcp','rw_gateway','rw_mehan','rw_merchant'):
        n,a,b = matched(rr/'smoke-v3-rw',method,'bare')
        lines.append(f"| {method} | {n} | {ratio(a['tokens'],b['tokens'])} | {ratio(a['decisions'],b['decisions'])} | {ratio(a['requests'],b['requests'])} | {a['correct']}/{a['answers']} |")
    lines.extend(['','[组合主实验](../combo-final2) · [七组开发对照](../smoke-v3-rw) · [字段实验矩阵](matrix.json)',''])
    tmp = root/'comparison.md.tmp'
    tmp.write_text('\n'.join(lines))
    tmp.replace(root/'comparison.md')
    return len(rows)==len(matrix)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('--watch',action='store_true')
    a=p.parse_args()
    cached={}
    while True:
        if refresh(a.root,cached) or not a.watch:
            break
        time.sleep(45)
