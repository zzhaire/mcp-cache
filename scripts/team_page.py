"""The plain-language result page of the team case set: docs/team-report.html.

usage: python scripts/team_page.py results/team-report.json [out.html]

The input is what ``scripts/team_report.py ... --vs strong,bare --json`` wrote,
with arms named bare, strong, unified, tuned, final.
"""
import json
import sys
from pathlib import Path

ARMS = (("bare", "不用缓存", "c-bare"), ("strong", "强基线（固定规则缓存）", "c-strong"),
        ("unified", "我们·调参前", "c-before"), ("final", "我们·自动调参后", "c-ours"))
METRICS = (("token", "输入 token"), ("轮数", "模型思考轮数"), ("请求", "发给服务器的请求"))
FAMILIES = (("team_relay", "流水线接力", "接单 → 分析 → 复核 → 汇报，四个智能体共用一个 Host，后面的要用前面读过的值"),
            ("team_fanout", "牵头 + 分工", "牵头智能体先查一遍，三个专项智能体和一个汇总智能体各取所需"),
            ("team_compact", "历史被压缩", "一个智能体，历史只剩问答摘要，在两次写操作之间反复回到同一批值"),
            ("team_sessions", "跨会话续做", "三个会话先后接手同一件没做完的事，彼此看不到对方的对话"),
            ("team_control", "对照（没东西可复用）", "同样长度，但问的都是易变值、刚被改过的值、新值"))

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#1c2330;--mute:#5d6878;--line:#d9dee6;--accent:#0b6e6e;
--good:#11734b;--bad:#b3402a;--c-bare:#9aa4b2;--c-strong:#52627a;--c-before:#8fc9c4;--c-ours:#0b6e6e;
--font:"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif}
/* layout: one reading column, cards for each section, diagrams as flex rows */
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#12161c;--card:#1a2029;--ink:#e6eaf0;
--mute:#9aa6b6;--line:#2c3542;--accent:#4fc4bd;--good:#5fd09a;--bad:#f08a72;--c-bare:#667284;
--c-strong:#9fb0c8;--c-before:#2f7f7a;--c-ours:#4fc4bd}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 var(--font)}
main{max-width:980px;margin:0 auto;padding:32px 20px 64px;display:flex;flex-direction:column;gap:22px}
h1{font-size:28px;line-height:1.3;margin:0;text-wrap:balance}h2{font-size:20px;margin:0 0 10px}
h3{font-size:16px;margin:14px 0 6px}p{margin:6px 0}small,.mute{color:var(--mute)}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:20px 22px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-top:12px}
.tile{border:1px solid var(--line);border-radius:8px;padding:12px 14px}
.tile b{display:block;font-size:30px;line-height:1.2;font-variant-numeric:tabular-nums}
.good{color:var(--good)}.bad{color:var(--bad)}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:15px}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left;white-space:normal}th{color:var(--mute);font-weight:500}table.left th,table.left td{text-align:left;white-space:normal}
.scroll{overflow-x:auto}
.bars{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:18px}
.bar{display:grid;grid-template-columns:8.5em 1fr 3.2em;gap:8px;align-items:center;font-size:14px;margin:5px 0}
.bar i{display:block;height:16px;border-radius:3px}.bar span:last-child{text-align:right;font-variant-numeric:tabular-nums}
.c-bare{background:var(--c-bare)}.c-strong{background:var(--c-strong)}.c-before{background:var(--c-before)}.c-ours{background:var(--c-ours)}
.flow{display:flex;flex-wrap:wrap;gap:6px;align-items:stretch}
.box{flex:1 1 150px;border:1.5px solid var(--line);border-radius:8px;padding:10px 12px;font-size:14.5px;line-height:1.55}
.box b{display:block;margin-bottom:2px}.box.host{border-color:var(--accent)}.box.key{background:color-mix(in srgb,var(--accent) 10%,transparent);border-color:var(--accent)}
.arrow{flex:0 0 auto;align-self:center;color:var(--mute);font-size:20px}
.steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:8px;margin-top:8px}
.tag{display:inline-block;font-size:12px;padding:0 7px;border-radius:10px;border:1px solid var(--accent);color:var(--accent);margin-left:4px}
ol,ul{margin:6px 0;padding-left:1.3em}code{font-size:.92em;background:color-mix(in srgb,var(--mute) 14%,transparent);padding:1px 5px;border-radius:4px}
.loop{text-align:center;color:var(--mute);font-size:14px;margin-top:6px}
"""


def pct(value, digits=0):
    return f"{value * 100:+.{digits}f}%"


def cls(value, tolerance=0.02):
    return "good" if value < -tolerance else ("bad" if value > tolerance else "")


def main(argv):
    report = json.loads(Path(argv[0]).read_text())
    out = Path(argv[1] if len(argv) > 1 else "docs/team-report.html")
    means, vs = report["means"], report["vs"]
    runs = report["runs"]
    per_case = min(runs.values()) // report["cases"]
    fs, fb = vs["final vs strong"], vs["final vs bare"]

    def tile(label, cell):
        return (f'<div class="tile"><span class="mute">{label}</span>'
                f'<b class="{cls(cell[0])}">{pct(cell[0])}</b>'
                f'<small>95% 区间 {pct(cell[1])} ~ {pct(cell[2])}</small></div>')

    tiles = "".join(tile(name + "（对强基线）", fs["all"][key]) for key, name in METRICS)
    bars = ""
    for key, name in METRICS:
        base = means["all"]["bare"][key]
        rows = ""
        for arm, label, colour in ARMS:
            value = means["all"][arm][key] / base
            rows += (f'<div class="bar"><span>{label.split("（")[0]}</span>'
                     f'<span><i class="{colour}" style="width:{min(value, 1.2) / 1.2 * 100:.1f}%"></i></span>'
                     f'<span>{value * 100:.0f}</span></div>')
        bars += f"<div><h3>{name}</h3>{rows}</div>"
    table = ""
    for arm, label, _ in ARMS:
        row = means["all"][arm]
        table += (f"<tr><td>{label}</td><td>{row['token'] / 1e3:.0f} 千</td><td>{row['轮数']:.1f}</td>"
                  f"<td>{row['请求']:.1f}</td><td>{row['答对'] * 100:.1f}%</td></tr>")
    family_rows = ""
    for fam, name, what in FAMILIES:
        cells = "".join(f'<td class="{cls(fs[fam][key][0], 0.05)}">{pct(fs[fam][key][0])}</td>'
                        for key, _ in METRICS)
        family_rows += f"<tr><td><b>{name}</b><br><small>{what}</small></td>{cells}</tr>"
    before = vs["unified vs strong"]["all"]
    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>团队协作 case 集与自动调参结果</title><style>{CSS}</style></head><body><main>
<header><h1>新 case 集（多智能体协作）+ 自动调参：比强基线少用 {-fs['all']['token'][0]*100:.0f}% 的 token、{-fs['all']['轮数'][0]*100:.0f}% 的思考轮数</h1>
<p class="mute">2026-12-05 · 真实模型 Claude Haiku · {report['cases']} 个留出 case × 每个方法至少 {per_case} 次运行 · 尚未提交、未冻结</p></header>

<section><h2>一句话结论</h2>
<p>当<strong>要做决定的那个智能体手里没有这个值</strong>（别的智能体读的、上一个会话读的、历史被压缩掉了），Host 把还有效的值直接递给它，
它就不用再走“登录 → 列清单 → 读值”这一串。在这种场景下，自动调出来的策略相对强基线：</p>
<div class="tiles">{tiles}</div>
<p>相对完全不用缓存：token {pct(fb['all']['token'][0])}，轮数 {pct(fb['all']['轮数'][0])}，请求 {pct(fb['all']['请求'][0])}。
调参前的同一算法相对强基线只有 token {pct(before['token'][0])}、轮数 {pct(before['轮数'][0])}，而且请求多 {pct(before['请求'][0])}。
<strong>请求数和强基线打平（区间含 0），没有赢</strong>：强基线在“省请求”上本来就很强，我们多省的是模型的轮数和 token。</p></section>

<section><h2>四种方法对比（不用缓存 = 100，越短越好）</h2><div class="bars">{bars}</div>
<div class="scroll"><table style="margin-top:14px"><tr><th>每个 case 平均</th><th>输入 token</th><th>思考轮数</th><th>服务器请求</th><th>答对率</th></tr>{table}</table></div>
<p class="mute">答对率只是护栏：四种方法都在 99% 以上，彼此没有差别。</p></section>

<section><h2>新 case 集：五类场景，40 个 case</h2>
<p>每类 8 个（不同随机种子，各有自己的账户、商品、汇率和操作计划）；前 4 个种子用来调参，后 4 个只用来报告结果。
问题大多是间接点名（“我名下所有账户的余额”“叫 Desk 和 Lamp 的商品类别”），所以没有帮助时必须先列清单再读值。</p>
<div class="scroll"><table><tr><th>场景（下面的数字 = 调参后相对强基线）</th><th>token</th><th>轮数</th><th>请求</th></tr>{family_rows}</table></div>
<p><strong>对照组是如实保留的代价</strong>：没有东西可复用时，预读会白花请求。按家族的数字每类只有 4 个 case，波动大，只看方向。</p></section>

<section><h2>算法流程：每一轮 Host 做什么</h2>
<div class="flow">
<div class="box"><b>① 用户/上游消息到达</b>可能来自另一个智能体或新会话</div><div class="arrow">→</div>
<div class="box host"><b>② Host 先确认登录还有效</b>失效就什么都不递（安全锁，不参与调参）</div><div class="arrow">→</div>
<div class="box host key"><b>③ 旧值还作数吗？</b>只有消息里说了“再查一次 / 最新 / 当前值”才重新读；否则在有效期内继续用<span class="tag">调出</span></div><div class="arrow">→</div>
<div class="box host key"><b>④ 预读</b>消息点名的、以前读过但已过期的值，Host 自己先读；写操作之后也读一次<span class="tag">调出</span><br>先“排练”不发请求，确认能替模型省掉一轮才真读；不划算就退回排练<span class="tag">新增</span></div><div class="arrow">→</div>
<div class="box host key"><b>⑤ 写“小抄”</b>把还有效的值（最多 24 条）放进提示词末尾<span class="tag">调出</span></div><div class="arrow">→</div>
<div class="box"><b>⑥ 模型决定</b>小抄里有 → 直接回答（省掉几轮）；没有 → 照常调用工具，结果进缓存</div>
</div>
<p class="mute">排练（影子预读）：Host 只记下“本来会预读哪些值”。这一轮模型自己发的读请求如果全在这份清单或缓存的有效值里，说明预读本可以省掉这一轮，下一轮开始真读。真读之后模型仍自己去读，就算不划算，退回排练。这是唯一按 case 在线自适应的部分，排练本身不花请求。</p></section>

<section><h2>自动调参（RSI 循环）怎么跑</h2>
<div class="flow">
<div class="box"><b>当前最好的策略</b>起点：已冻结的 unified</div><div class="arrow">→</div>
<div class="box"><b>每次只改一个参数</b>15 个参数、预先登记的取值，约 25–30 个候选</div><div class="arrow">→</div>
<div class="box"><b>离线打分</b>真 runner + 真服务器 + 照参考解走的脚本智能体，20 个调参 case；分数 = 轮数、请求、提示词长度相对不用缓存的平均比</div><div class="arrow">→</div>
<div class="box host"><b>安全护栏</b>16 个“外部改数据 / 登录被撤销”的 case 上只要递出一次过期值，直接淘汰</div><div class="arrow">→</div>
<div class="box"><b>取最好的一个</b>有提升就回到第一步，没有就停</div>
</div>
<div class="loop">↺ 共 5 轮停下，第 6 项是按真实运行的证据手工加的；全程不花模型额度，之后才用真实模型在留出 case 上验证</div>
<h3>它依次选了什么（模拟分数，越低越好）</h3>
<div class="scroll"><table class="left"><tr><th>轮次</th><th>改动</th><th>分数</th><th>白话</th></tr>
<tr><td>起点</td><td>unified</td><td>0.925</td><td></td></tr>
<tr><td>1</td><td><code>ttl.renew_reasked = "recheck"</code></td><td>0.771</td><td>不再因为“又被问到”就把旧值作废，除非用户明说要重查</td></tr>
<tr><td>2</td><td><code>publish.max_items = 24</code></td><td>0.732</td><td>小抄从 12 条放宽到 24 条，一次能盖住整个问题</td></tr>
<tr><td>3</td><td><code>prefetch.after_write = true</code></td><td>0.700</td><td>写完之后 Host 把被改的值读回来，模型不用再读一轮</td></tr>
<tr><td>4</td><td><code>prefetch.skip_seen = false</code></td><td>0.693</td><td>模型自己读过的值也照样预读（多智能体下它常常并没有）</td></tr>
<tr><td>5</td><td><code>prefetch.pause_after = 1</code></td><td>0.689</td><td>预读不划算就停（12-05 新加）</td></tr>
<tr><td>手工</td><td><code>prefetch.shadow_first = true</code></td><td>0.70 左右</td><td>先排练再真读。模拟分数略差（脚本智能体太听话，低估了它），按真实运行采用</td></tr></table></div>
<p>被护栏挡掉的例子：<code>renew_reasked = false</code>（永不重查）分数一样好，但在外部改数据的 case 上会递出过期值。</p></section>

<section><h2>“每个 case 用不同参数”有没有用</h2>
<ul><li>按场景家族各调一套参数：留出 case 上（模拟）轮数 −27.8%，反而不如全局一套的 −31.4%；请求 −42.3% 对 −38.8%。互有胜负，不值得为它多一层选择器。</li>
<li>家族之间真正不同的只有一处：对照组想关掉预读。所以改成在线判断，让 Host 自己看预读有没有省到轮数。
对照组相对强基线多出的请求：不判断 {pct(vs['nopause vs strong']['team_control']['请求'][0])} → 不划算就暂停 {pct(vs['pause vs strong']['team_control']['请求'][0])} → 先排练再真读 {pct(fs['team_control']['请求'][0])}。</li>
<li>代价：和“不划算就暂停”那一版相比，总请求 {pct(vs['final vs pause']['all']['请求'][0],1)}，token {pct(vs['final vs pause']['all']['token'][0],1)}、轮数 {pct(vs['final vs pause']['all']['轮数'][0],1)}（后两项区间含 0）。</li>
<li>顺带的发现：每个 case 真正发出的预读请求从 7–13 个降到 1–5 个，轮数几乎没变。省轮数主要靠把缓存里还有效的值递给模型，预读只是次要机制。</li></ul></section>

<section><h2>需要如实说明的限制</h2>
<ul><li>case 是自建的银行/商店域，不是公开基准；场景是按“智能体手里没有值”专门构造的。普通不压缩的长对话里模型自己记得，缓存帮不上（昨天的试点）。</li>
<li>每个方法每个 case 至少 {per_case} 次运行，共 {report['cases']} 个 case；总体区间可信，按家族的数字只看方向。</li>
<li>请求数只是和强基线持平；对照组上请求仍多 {pct(fs['team_control']['请求'][0])}，“牵头 + 分工”上也多 {pct(fs['team_fanout']['请求'][0])}。</li>
<li>离线模拟里的智能体完全信任小抄，是上限估计，只用来给候选排序，不当结果报。</li>
<li>“再查一次”靠关键词识别（again / latest / current values / recheck），依赖措辞。</li>
<li>只在 Haiku 上验证过。代码和配置都没有提交；<code>test_freeze</code> 在重新冻结之前会失败。</li></ul>
<h3>文件</h3>
<p><code>data/lab_team.py</code>（case 生成）· <code>ours/sim.py</code>（离线模拟）· <code>ours/autotune.py</code>（调参循环）·
<code>configs/tuned/team.final.json</code>（最终策略）· <code>scripts/team_report.py</code>（对比统计）</p></section>
</main></body></html>
"""
    out.write_text(html)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1:])
