"""Standalone version of the request chart for local sharing."""

from html import escape
from pathlib import Path


def chart(rows, out):
    current, bare = [r["cost"] for r in rows[:2]]
    assert current == 1729 and bare == 3309
    colors = {
        "reference": "#68818E",
        "host": "#107D70",
        "literature": "#416BA2",
        "internal": "#957851",
    }
    parts = [
        """<svg xmlns="http://www.w3.org/2000/svg" width="1140" height="766" viewBox="0 0 1140 766" role="img" aria-labelledby="title desc">
<title id="title">90 题实际服务端请求数与通过数</title><desc id="desc">比较两条基线、Host 保护策略、四项相关工作和内部对照。横条按实发线性缩放。</desc>
<style>text{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif;font-variant-numeric:tabular-nums}</style>
<rect width="1140" height="766" fill="#fff"/>"""
    ]

    def text(x, y, value, weight=400, color="#183646", size=16, align="start"):
        parts.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{align}">{escape(str(value))}</text>'
        )

    text(32, 43, "原 90 题  ·  实际服务端请求数", 700, size=27)
    text(
        32,
        74,
        "固定脚本调用本地 MCP 服务　/　包含登录、目录、失败和重试　/　另测 133 组专项单独计分",
        color="#526B76",
        size=15,
    )
    for i, (key, name) in enumerate(
        zip(colors, ("请求基线", "Host 方案", "Related Work 核心机制", "内部对照"))
    ):
        x = [34, 184, 340, 595][i]
        parts.append(
            f'<rect x="{x}" y="99" width="11" height="11" rx="2" fill="{colors[key]}"/>'
        )
        text(x + 19, 110, name, size=14)
    parts.append(
        '<rect x="24" y="131" width="1092" height="36" fill="#EDF3F4" rx="5"/>'
    )
    text(36, 155, "方法", 600, size=14)
    text(273, 155, "实发请求", 600, size=14)
    for x, head in zip(
        [674, 785, 891, 994, 1100],
        ["次数", "较现有", "较无缓存", "原题通过", "专项通过"],
    ):
        text(x, 155, head, 600, size=14, align="end")
    largest = max(r["cost"] for r in rows)
    y = 168
    for i, r in enumerate(rows):
        if i and r["category"] != rows[i - 1]["category"]:
            y += 8
            parts.append(f'<path d="M28 {y-5}H1112" stroke="#CBD8DB"/>')
        if r["arm"] == "guarded_single":
            parts.append(
                f'<rect x="24" y="{y}" width="1092" height="39" fill="#E7F5F0" rx="4"/>'
            )
        c = colors[r["category"]]
        n = r["cost"]
        text(36, y + 25, r["caption"], 600, size=15)
        parts.append(
            f'<rect x="273" y="{y+13}" width="320" height="13" rx="3" fill="#EDF1F2"/><rect x="273" y="{y+13}" width="{n*320/largest:.2f}" height="13" rx="3" fill="{c}"/>'
        )
        text(674, y + 25, f"{n:,}", 650, align="end")
        for j, b in enumerate((current, bare)):
            text(
                [785, 891][j],
                y + 25,
                "基准" if i == j else f"{(n-b)/b:+.2%}",
                color="#516874",
                size=15,
                align="end",
            )
        for x, score, total in [
            (994, r["pass90"], 90),
            (1100, r["ext"][0] if r["ext"] else None, 133),
        ]:
            text(
                x,
                y + 25,
                f"{score}/{total}" if score is not None else "—",
                600,
                (
                    "#70818C"
                    if score is None
                    else "#006B60" if score == total else "#974126"
                ),
                size=15,
                align="end",
            )
        y += 39
    assert y == 660
    text(
        34,
        692,
        "蓝色为仓库实现的核心机制。FastMCP 命中仍计入实发，Gateway 包含搜索请求，Merchant 已修正脚本与时间分类。",
        size=14,
        color="#516874",
    )
    text(
        34,
        718,
        "按类型保护在额外的同轮撤权测试中通过 0/2，按权限保护通过 2/2。额外测试未计入原题和专项。",
        size=14,
        color="#516874",
    )
    text(
        34,
        744,
        "横条从零起算。负数表示请求减少。破折号表示未测。各方案通过数不同，请结合正确性比较请求量。",
        size=14,
        color="#516874",
    )
    Path(out).write_text("\n".join(parts + ["</svg>"]), encoding="utf-8")
