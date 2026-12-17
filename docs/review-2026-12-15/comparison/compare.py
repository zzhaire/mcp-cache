"""Read archived runs, check the case sets, and build the offline comparison."""

import csv, json, sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.parent.parent / "review-2026-12-14"
NAMES = {
    "edges": "边界",
    "collections": "集合查询",
    "twins": "操作时序",
    "shock": "目录变化",
    "mixed": "混合场景",
    "cross": "跨操作影响",
    "reports": "汇总",
    "rotate": "汇总顺序",
    "quote": "报价与余额",
    "order": "更新顺序",
    "revoke": "逐次撤权",
    "triad": "同类商品",
    "payment": "支付准备",
    "profile": "资料变化",
}
EXPECTED = dict(zip(NAMES, [17, 4, 9, 10, 8, 16, 8, 8, 13, 8, 13, 9, 6, 4]))
SUITES = {
    "lab-stress": "压力",
    "lab-team-dev": "团队",
    "smoke-v6": "迁移",
    "lab": "基础",
    "lab-gain": "收益",
    "lab-long": "长任务",
    "lab-session": "会话",
    "lab-par": "多代理",
}
# Only the modes in this table have receipts for all 90 original tasks.
RELATED = {
    "rw_openai": "B1 OpenAI Agents SDK",
    "rw_fastmcp": "B2 FastMCP · 默认",
    "rw_gateway": "B3 MCP Gateway",
    "rw_merchant": "B4 Merchant · 已校正",
    "rw_mehan": "诊断 · Mehan",
    "strong": "内部 · Strong",
}
FEATURED = {
    "4 original": ("reference", "现有方案 · unified_team"),
    "4 bare": ("reference", "无缓存 · bare"),
    "27 verified": ("host", "v27 · verified"),
    "29 narrow": ("host", "v29 · 仅修原题"),
    "29 target_single": ("host", "v29 · 按类型保护"),
    "29 guarded_single": ("host", "v29 · 按权限保护"),
    **{
        ("30 " if m in ("rw_fastmcp", "rw_merchant") else "29 ")
        + m: ("literature" if m not in ("strong", "rw_mehan") else "internal", label)
        for m, label in RELATED.items()
    },
}
PLANS = """
29 guarded_single 按权限保护全部登录读取，敏感查询按需发送
29 target_single 按数据类型保护，其他登录读取当轮确认
29 narrow 仅实时读取余额并约束跨轮披露
29 rw_openai 工具列表缓存
30 rw_fastmcp 服务端响应及工具列表缓存
29 rw_gateway 混合检索与前置工具推荐
30 rw_merchant 校正时间分类与脚本对齐后的语义答案缓存
29 rw_mehan 仅复用失败状态
29 strong 固定规则，能力对等
27 verified 逐次验证，实时核验可变资料
28 flight 仅合并未完成的同一操作
27 plain 保留完整登录准备
27 shield 保留多字段复查和业务读取
25 strict 仅简化已登录应用的身份查询
26 settle 延后补查缺少的数据
26 inline 在原调用位置推算结果
27 bracket 实查目录和同类首尾商品
27 confirm 至少观测两次再复用
27 fast 首次观测后复用定位信息和代表值
25 isolate 全账户及余额商品混查仍逐项读取
25 diverse 同类字段汇总也逐项复查
25 adjacent 相邻两轮相同需求逐项复查
25 survey 只在整体汇总时简化读取
25 pilot 按会话和已知对象动态选择
28 decision 同一决策步共享读取
28 turn 同一轮共享读取
28 stationary 跨步骤共享静态标注项
28 segment 跨步骤共享更多只读结果
16 strict 历史对照，按明确到期时间拦截无效发送
4 bare 无缓存 bare
4 original 现有方案 unified_team
3 revision 服务端同步版本，仅供参考
4 precise 纯客户端按需预读
5 receipts 按需预读并记录已取得的结果
5 demand 关闭预读
11 shared 共享商品名与编号
12 both 集合分页与专辑查询
15 owned Host 自动查询并整理答案
19 verified 预读与当前读取配对，检查会话
20 guard 注销后拦截无凭证查询
20 directory 复用账户和商品目录
21 full 提前结束、绑定会话与集合查询
21 joint 按名称直接查商品并调整排序
22 bound 按需绑定目录与对象
22 retained 保留全部目录并推迟逐曲读取
23 joint 两轮遍历对比排名
24 broad 同类商品取代表值
24 products 合并同时提交的同一商品读取
24 branch 库存为零时提前结束判断
25 fenced 保留业务读取和多字段身份复查
26 base 复跑 v25 fenced
28 base 复跑 v27 verified
"""
NOTES = {
    "29 guarded_single": "原题、专项之外的账户目录撤权测试 2/2。另测 7 个探针，故意不复查的用例失败。实验分支，未设为默认。",
    "29 target_single": "额外的同轮账户目录撤权测试 0/2，两次均向调用方返回已撤权数据。仅作对照。",
    "29 narrow": "仅修复原题 14 次问题。专项中仍会返回旧值或在撤权后交付。",
    "29 rw_openai": "仓库的核心机制实现。保留工具目录缓存。固定脚本无法衡量模型选工具的能力。",
    "30 rw_fastmcp": "默认启用工具结果与目录缓存。64 道错题中有 61 道出现旧值或撤权后交付。仅保留目录缓存时通过 87/90。缓存命中仍计一次实发。",
    "29 rw_gateway": "仓库的核心机制实现。工具推荐请求计入实发。固定脚本无法衡量模型选择工具的收益。",
    "30 rw_merchant": "已修复命中后的脚本轮次和环境时钟，并识别隐含实时查询、排除环境时间前缀。工具交付审计不覆盖整段答案，原题按最终判分统计。",
    "29 rw_mehan": "内部构造的失败状态诊断对照。Mehan 研究未提供可执行的复用算法。",
    "29 strong": "内部能力对等对照，保留身份恢复和操作状态查询，使用固定规则。",
    "16 strict": "后续定向 18/21，省略目录查询会改变事件触发时点。",
    "3 revision": "依赖服务端版本同步，不满足本次约束。共享内存校验不算 MCP 请求。",
    "4 bare": "无缓存历史参照，正确率不同。",
    "4 original": "原题中有过期值和撤权后交付。专项来自 v29 按原配置复跑，90 题逐题对账一致。",
    "4 precise": "额外混合测试 8/8。",
    "5 receipts": "额外混合测试 8/8。",
    "5 demand": "额外混合测试 8/8，少披露 7 条。",
    "11 shared": "相对 v5 少 51 次，后续发现省略目录查询会影响事件时序。",
    "12 both": "相对 v11 少 45 次，收益集中在同源任务的 3 个变体。",
    "15 owned": "扩大 Host 接管范围，实发与 v12 相同。",
    "19 verified": "定向 21/21，独立预读压力 100/100。该压力集实发 2,540 次，v16 为 2,860 次。",
    "20 guard": "当轮专项 21/21，进程内压力 1,100/1,100。",
    "20 directory": "当轮额外 MCP 8/12，进程内压力 700/1,100。",
    "21 full": "旧专项 21/21，时序 3/9。",
    "21 joint": "旧专项 19/21，选歌写入 1/4。",
    "22 bound": "旧专项 22/34，目录变化 2/10。",
    "22 retained": "旧专项 34/34，目录变化 10/10，选歌固定评分 7/10。",
    "23 joint": "旧专项 34/34，目录变化 10/10，选歌固定评分 12/12。最后读取后更新仍可选错。",
    "24 broad": "新增专项 14/16。",
    "24 products": "新增专项 13/16。",
    "24 branch": "新增专项 15/16。",
    "25 fenced": "原测 80/80，同规则后续复跑见 v27 shield。",
    "26 base": "原测 114/114，同规则后续复跑见 v27 shield。",
    "27 shield": "与 v25 fenced、v26 base 的重叠专项逐项复核。",
    "27 verified": "v28 base 逐题复跑一致。另列的故意不复查探针失败。",
    "28 flight": "原 90 题中没有相同操作的并发重入。",
    "28 base": "对 v27 verified 的复跑，不算独立方案。",
    "28 decision": "另测两个同一步撤权副本时，两次都发生撤权后交付。",
}


def load(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write(name, cols, data):
    with (HERE / name).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(data)


def path(v):
    return (
        (OLD if v < 19 else HERE.parent)
        / f"v{v}"
        / ("scripted.csv" if v < 19 else "final-cases.csv" if v == 19 else "cases.csv")
    )


def source(v, mode, name="cases"):
    if v in (29, 30):
        return path(v).with_name(("rw-" if mode in RELATED else "") + name + ".csv")
    return path(v)


@lru_cache(None)
def records(v, mode):
    col = {
        3: "arm",
        4: "arm",
        5: "arm",
        11: "variant",
        15: "host_plan",
        16: "arm16",
        28: "variant",
    }.get(v, "mode")
    return [t for t in load(source(v, mode)) if v == 19 or t[col] == mode]


def iscore(t):
    return t["suite"] in SUITES and t.get("part", t.get("group", "checks")) in (
        "checks",
        "extra",
        "transfer",
    )


def core(v, m):
    data = [t for t in records(v, m) if iscore(t)]
    assert len(data) == 90, (v, m, len(data))
    assert all(t.get("paid", t["requests"]) == t["requests"] for t in data)
    return {t["case"]: t for t in data}


def total(rows, k):
    return sum(int(r[k]) for r in rows)


def modeparts(v, m):
    if v == 25 and m != "fenced":
        return list(NAMES)[8:]
    if v == 26 and m != "base":
        return list(NAMES)[11:]
    return []


def extra(v, m):
    return [
        t for t in records(v, m) if t.get("part") in NAMES and t["suite"] != "probe"
    ]


def check(t):
    return (t["part"], t["case"])


def harvest(folder):
    supplement = []
    for line in PLANS.splitlines():
        if not line:
            continue
        z, m, _ = line.split(" ", 2)
        for part in modeparts(int(z), m):
            rows = load(folder / f"{m}-{part}.csv")
            assert len(rows) == EXPECTED[part] and all(
                t["mode"] == m and t["paid"] == t["requests"] for t in rows
            )
            supplement.extend(dict(version=z, part=part, **t) for t in rows)
    assert len(supplement) == 356
    write(
        "supplement.csv",
        list(supplement[0]),
        [[row[k] for k in supplement[0]] for row in supplement],
    )


BASES = ("original", "bare")


def reference_data(folder=None):
    replay = []
    ledger = []
    if folder is not None:
        for arm in BASES:
            for part in ("checks", "extra", "transfer"):
                replay.extend(load(folder / f"{part}-{arm}.csv"))
                ledger.extend(load(folder / f"{part}-{arm}-tools.csv"))
    else:
        replay = load(HERE / "baselines.csv")
        ledger = load(HERE / "baseline-tools.csv")
    assert len(replay) == len({(r["arm"], r["case"]) for r in replay}) == 180
    lookup = {(r["arm"], r["case"]): r for r in replay}
    totals = {k: Counter() for k in lookup}
    for r in ledger:
        key = (r["arm"], r["case"])
        assert lookup[key]["suite"] == r["suite"]
        totals[key][r["tool"]] += int(r["requests"])
    byarm = {}
    for arm in BASES:
        byarm[arm] = []
        for k, old in core(4, arm).items():
            row = lookup[arm, k]
            assert sum(totals[arm, k].values()) == int(row["requests"])
            for field in (
                "passed",
                "requests",
                "stale_values",
                "after_revocation",
                "audit_check_failed",
                "audited_deliveries",
                "m2_hits",
                "prefetch",
                "published",
                "suite",
            ):
                assert row[field] == old[field], (arm, k, field, row[field], old[field])
            byarm[arm].append(Counter(totals[arm, k], requests=int(row["requests"])))
    if folder is not None:
        for file, items in [("baselines.csv", replay), ("baseline-tools.csv", ledger)]:
            cols = list(items[0])
            write(file, cols, [[t[k] for k in cols] for t in items])
    return byarm


def build():
    current, bare = [core(4, k) for k in BASES]
    live = reference_data()
    c, b = total(current.values(), "requests"), total(bare.values(), "requests")
    assert (c, b) == (1729, 3309)
    assert (
        total(current.values(), "passed") == 86 and total(bare.values(), "passed") == 88
    )
    hist = core(16, "strict")
    safe = core(27, "verified")
    assert len(hist) == len(safe) == 90
    assert (
        total(hist.values(), "requests") == 2369
        and total(safe.values(), "requests") == 2463
    )
    assert {
        t["case"]: t["requests"]
        for t in load(HERE.parent / "v25/baseline.csv")
        if t["suite"] in SUITES
    } == {k: t["requests"] for k, t in hist.items()}
    ref = {check(t) for t in extra(27, "verified")}
    assert len(ref) == 133
    for v, m, n in [(25, "fenced", 80), (26, "base", 114), (28, "base", 133)]:
        prior = {
            (t["part"], t["case"]): t
            for t in extra(27, "shield" if v != 28 else "verified")
        }
        assert len(extra(v, m)) == n
        for t in extra(v, m) + list(core(v, m).values()):
            match = (
                prior[check(t)]
                if check(t) in prior
                else (safe if v == 28 else core(27, "shield"))[t["case"]]
            )
            assert all(
                t[k] == match[k]
                for k in [
                    "requests",
                    "passed",
                    "answers",
                    "attempts",
                    "event_trace",
                    "fail_trace",
                ]
            )
    filled = load(HERE / "supplement.csv") if (HERE / "supplement.csv").exists() else []
    plans = []
    tools = []
    fields = {
        "账户目录": ["bank_list_accounts"],
        "商品目录": ["shop_list_items"],
        "商品详情": ["shop_get_item"],
        "曲目与搜索": [
            "spotify__show_playlist_library",
            "spotify__show_song",
            "spotify__search_songs",
        ],
        "资料和密码": [
            "supervisor__show_profile",
            "supervisor__show_account_passwords",
        ],
        "登录和工具发现": ["auth_login", "lab_list_tools"],
    }

    def breakdown(rows):
        totals = {k: sum(total(rows, f) for f in fs) for k, fs in fields.items()}
        totals["其余请求"] = total(rows, "requests") - sum(totals.values())
        assert totals["其余请求"] >= 0
        return totals

    co, bo = (breakdown(live[k]) for k in BASES)
    business = []
    matched = []
    bycase = []
    stress = []
    groups = []
    summary = []
    for line in PLANS.splitlines():
        if not line:
            continue
        z, m, name = line.split(" ", 2)
        key = z + " " + m
        v = int(z)
        label = RELATED.get(m, "v" + key) if v in (29, 30) else "v" + key
        orig = core(v, m)
        assert set(orig) == set(hist) and all(
            orig[k]["suite"] == hist[k]["suite"] for k in hist
        )
        a = list(orig.values())
        count = total(a, "requests")
        shared = [
            k
            for k in orig
            if all(arm[k]["passed"] == "1" for arm in (orig, current, bare))
        ]
        nc, no, nb = [
            sum(int(t[k]["requests"]) for k in shared) for t in (orig, current, bare)
        ]
        matched.append(
            [
                label,
                len(shared),
                nc,
                no,
                nc - no,
                f"{(nc-no)/no:+.2%}",
                nb,
                nc - nb,
                f"{(nc-nb)/nb:+.2%}",
            ]
        )
        delta = count - c
        rows = []
        for k, t in orig.items():
            x = int(t["requests"])
            item = [
                SUITES[t["suite"]],
                k,
                x,
                x - int(current[k]["requests"]),
                x - int(bare[k]["requests"]),
                int(t["passed"]),
                int(t["stale_values"]),
                int(t["after_revocation"]),
                int(t["m2_hits"]),
                int(t["published"]),
                int(t["prefetch"]),
            ]
            rows.append(item)
            bycase.append([label] + item)
        assert (
            sum(r[3] for r in rows) == count - c
            and sum(r[4] for r in rows) == count - b
        )
        for suite in SUITES.values():
            sub = [r for r in rows if r[0] == suite]
            n = sum(r[2] for r in sub)
            business.append(
                [
                    label,
                    suite,
                    len(sub),
                    sum(r[5] for r in sub),
                    n,
                    *[
                        x
                        for i in [3, 4]
                        for x in (n - sum(r[i] for r in sub), sum(r[i] for r in sub))
                    ],
                ]
            )
        ux = [r for r in a if r["suite"] == "lab-stress"]
        assert len(ux) == 30
        metrics = [
            total(a, c)
            for c in [
                "m2_hits",
                "published",
                "prefetch",
                "stale_values",
                "after_revocation",
                "audited_deliveries",
            ]
        ]
        bal = next(
            (total(a, c) for c in ["balances", "ok_bank_get_balance"] if c in a[0]),
            None,
        )
        stressrows = []
        bins = []
        note = NOTES.get(key, "")
        if v in (29, 30) and m in RELATED:
            if m == "rw_gateway":
                note += f" 工具搜索 {total(a,'searches'):,} 次。"
            if m == "rw_merchant":
                note += f" 答案命中 {total(a,'answer_hits'):,} 轮。"
            if total(a, "exhausted"):
                note += f" 用尽步数预算 {total(a,'exhausted')} 题。"
        detail = None
        if key == "4 original" or (
            v >= 25 and key not in ("25 fenced", "26 base") and m not in RELATED
        ):
            orig_ext = extra(29, "base") if key == "4 original" else extra(v, m)
            merged = orig_ext + [
                t for t in filled if t["version"] == z and t["mode"] == m
            ]
            assert {check(t) for t in merged} == ref and len(merged) == 133, (
                label,
                len(merged),
            )
            assert Counter(t["part"] for t in merged) == EXPECTED
            assert all(t["paid"] == t["requests"] for t in merged)
            for t in merged:
                item = [
                    NAMES[t["part"]],
                    t["case"],
                    int(t["passed"]),
                    int(t["requests"]),
                    int(t["stale_values"]),
                    int(t["after_revocation"]),
                    int(t["audit_check_failed"]),
                    t["failures"],
                    "补测" if "version" in t else "归档",
                ]
                stress.append([label] + item)
                stressrows.append(item)
            detail = [
                total(merged, c)
                for c in [
                    "passed",
                    "requests",
                    "stale_values",
                    "after_revocation",
                    "audit_check_failed",
                ]
            ]
            for p, desc in NAMES.items():
                sub = [r for r in merged if r["part"] == p]
                g = [
                    desc,
                    total(sub, "passed"),
                    len(sub),
                    total(sub, "requests"),
                    total(sub, "stale_values"),
                    total(sub, "after_revocation"),
                ]
                bins.append(g)
                groups.append([label] + g)
            if len(orig_ext) < 133:
                note += f" 归档 {total(orig_ext,'passed')}/{len(orig_ext)}，本次补测 {detail[0]-total(orig_ext,'passed')}/{133-len(orig_ext)}。"
        gained = sum(r[3] < 0 for r in rows)
        loss = sum(r[3] > 0 for r in rows)
        info = [
            label,
            name,
            count,
            delta,
            f"{delta/c:+.2%}",
            count - b,
            f"{(count-b)/b:+.2%}",
            total(a, "passed"),
            total(ux, "passed"),
            gained,
            loss,
            sum(r[4] < 0 for r in rows),
            sum(r[4] > 0 for r in rows),
            bal,
            *metrics,
            *(detail or [""] * 5),
            note.strip(),
            str(source(v, m).relative_to(HERE.parent.parent)),
        ]
        summary.append(info)
        diffs = []
        if v >= 21 or (v == 4 and m in BASES):
            ledger = live[m] if v == 4 else a
            if v in (29, 30):
                counts = {k: Counter() for k in orig}
                for t in load(source(v, m, "tools")):
                    if (
                        t["mode"] == m
                        and t["part"] in ("checks", "extra", "transfer")
                        and t["case"] in counts
                    ):
                        counts[t["case"]][t["tool"]] += int(t["requests"])
                for k, tally in counts.items():
                    assert sum(tally.values()) == int(orig[k]["requests"])
                    tally["requests"] = int(orig[k]["requests"])
                ledger = list(counts.values())
            for desc, n in breakdown(ledger).items():
                diffs.append([desc, n, co[desc], n - co[desc], bo[desc], n - bo[desc]])
                tools.append([label, *diffs[-1]])
        category, caption = FEATURED.get(key, ("", ""))
        plans.append(
            dict(
                feature=list(FEATURED).index(key) + 1 if key in FEATURED else 0,
                caption=caption,
                category=category,
                diffs=diffs,
                id=label,
                version=v,
                arm=m,
                title=name,
                cost=count,
                delta=delta,
                pass90=info[7],
                pass30=info[8],
                gained=gained,
                loss=loss,
                bal=bal,
                metrics=metrics,
                ext=detail,
                groups=bins,
                stress=stressrows,
                rows=rows,
                note=note.strip(),
                link=("../" if v >= 19 else "../../review-2026-12-14/")
                + f"v{v}/README.md",
            )
        )
        print(label, count, info[7], gained, loss, detail or "")
    write(
        "summary.csv",
        "方案 机制 实发请求 较现有方案次数 较现有方案百分比 较无缓存次数 较无缓存百分比 原题通过数_90 原压力通过数_30 较现有方案减少题数 较现有方案增加题数 较无缓存减少题数 较无缓存增加题数 成功余额读取 M2命中 主动披露 预读 原题旧值 原题撤权后交付 原题交付审计 专项通过数_133 专项请求 专项旧值 专项撤权后交付 专项审计失败 说明 原题来源".split(),
        summary,
    )
    write(
        "original.csv",
        "方案 组别 题目 实发 较现有方案 较无缓存 通过 旧值 撤权后交付 M2命中 主动披露 预读".split(),
        bycase,
    )
    write(
        "stress.csv",
        "方案 专项 用例 通过 实发 旧值 撤权后交付 审计失败 未通过原因 来源".split(),
        stress,
    )
    write(
        "tools.csv",
        "方案 请求类别 实发 现有方案实发 较现有方案次数 无缓存实发 较无缓存次数".split(),
        tools,
    )
    write(
        "business.csv",
        "方案 组别 题数 通过数 实发 现有方案实发 较现有方案次数 无缓存实发 较无缓存次数".split(),
        business,
    )
    write("groups.csv", "方案 专项 通过数 组数 实发 旧值 撤权后交付".split(), groups)
    write(
        "matched.csv",
        "方案 共同答对题数 方案实发 现有实发 较现有次数 较现有百分比 无缓存实发 较无缓存次数 较无缓存百分比".split(),
        matched,
    )
    selected = sorted((p for p in plans if p["feature"]), key=lambda p: p["feature"])
    assert len(selected) == len(FEATURED)
    from request_chart import chart

    chart(selected, HERE / "related.svg")
    write(
        "related.csv",
        "类别 方案 版本或方法 实发请求 较现有方案 较无缓存 原题通过数_90 原压力通过数_30 专项通过数_133 说明".split(),
        [
            [
                t["category"],
                t["caption"],
                t["id"],
                t["cost"],
                f"{(t['cost']-c)/c:+.2%}",
                f"{(t['cost']-b)/b:+.2%}",
                t["pass90"],
                t["pass30"],
                t["ext"][0] if t["ext"] else "",
                t["note"],
            ]
            for t in selected
        ],
    )
    comparisons = load(HERE.parent / "v30/summary.csv")
    assert len(comparisons) == 8 and all(int(t["n"]) == 90 for t in comparisons)
    from html import escape

    formatted = []
    for t in comparisons:
        if t["variant"] in ("fastmcp", "temporal"):
            arm = "rw_fastmcp" if t["variant"] == "fastmcp" else "rw_merchant"
            point = next(item for item in selected if item["arm"] == arm)
            assert (point["cost"], point["pass90"]) == (
                int(t["requests"]),
                int(t["passed"]),
            )
        values = [
            t["label"],
            f"{int(t['requests']):,}",
            t["vs_bare"],
            t["passed"] + "/90",
            t["answer_hits"] if t["label"].startswith("Merchant") else "—",
        ]
        formatted.append(
            "<tr>" + "".join("<td>" + escape(s) + "</td>" for s in values) + "</tr>"
        )
    template = (
        (HERE / "template.html").read_text().replace("AUDIT_ROWS", "".join(formatted))
    )
    (HERE / "index.html").write_text(
        template.replace(
            "PLACEHOLDER",
            json.dumps(plans, ensure_ascii=False, separators=(",", ":")).replace(
                "</", "<\\/"
            ),
        )
    )


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--baselines":
        reference_data(Path(sys.argv[2]))
    elif len(sys.argv) > 1:
        harvest(Path(sys.argv[1]))
    build()
