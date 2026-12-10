#!/usr/bin/env python3
"""Generate the method-overview figure (SVG) for the Feishu whiteboard."""
import sys
from xml.sax.saxutils import escape

W, H = 1640, 1070
FONT = "Noto Sans SC, PingFang SC, sans-serif"
MONO = "Menlo, Consolas, monospace"

INK, SUB, MUTE = "#1f2937", "#4b5563", "#6b7280"
LINE = "#64748b"
BLUE, BLUE_BG, BLUE_SOFT = "#2563eb", "#f3f7ff", "#dbe7ff"
GREEN, GREEN_BG = "#15803d", "#ecfdf3"
ORANGE, ORANGE_BG = "#c2410c", "#fff4e0"
PURPLE, PURPLE_BG = "#6d28d9", "#f3efff"
GREY_BG, CARD = "#f6f7f9", "#ffffff"

out = []


def rect(x, y, w, h, fill=CARD, stroke="#cbd5e1", sw=1.2, rx=8, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
               f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')


def text(x, y, s, size=13, fill=INK, weight="normal", anchor="start", font=FONT):
    out.append(f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" '
               f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{escape(s)}</text>')


def line(points, stroke=LINE, sw=1.6, dash=None, arrow=True):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    pts = " ".join(f"{x},{y}" for x, y in points)
    out.append(f'<polyline points="{pts}" fill="none" stroke="{stroke}" stroke-width="{sw}"{d}/>')
    if arrow:
        (x0, y0), (x1, y1) = points[-2], points[-1]
        a = 8
        if x1 > x0:
            tri = [(x1, y1), (x1 - a, y1 - a / 2), (x1 - a, y1 + a / 2)]
        elif x1 < x0:
            tri = [(x1, y1), (x1 + a, y1 - a / 2), (x1 + a, y1 + a / 2)]
        elif y1 > y0:
            tri = [(x1, y1), (x1 - a / 2, y1 - a), (x1 + a / 2, y1 - a)]
        else:
            tri = [(x1, y1), (x1 - a / 2, y1 + a), (x1 + a / 2, y1 + a)]
        out.append('<polygon points="%s" fill="%s"/>' % (" ".join(f"{x},{y}" for x, y in tri), stroke))


def chip(x, y, w, label, fill="#eef2f7", color=SUB, h=22, mono=False, size=12, stroke="none"):
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2}" fill="{fill}" stroke="{stroke}"/>')
    text(x + w / 2, y + h / 2 + size * 0.36, label, size, color, "bold" if not mono else "normal",
         "middle", MONO if mono else FONT)


def badge(cx, cy, n, fill):
    out.append(f'<circle cx="{cx}" cy="{cy}" r="12" fill="{fill}"/>')
    text(cx, cy + 5, str(n), 13, "#ffffff", "bold", "middle")


# ---------------------------------------------------------------- title
text(24, 40, "MCP-Cache 方法总览", 24, INK, "bold")
text(264, 40, "Host 统一管理四类状态：工具调用先查缓存；模型每次决策前，只披露仍有效且与当前问题相关的值",
     14, MUTE)

# ---------------------------------------------------------------- panels
TOP, BOT = 62, 758
rect(24, TOP, 300, BOT - TOP, GREY_BG, "#d7dce3", 1.2, 14)
rect(350, TOP, 960, BOT - TOP, BLUE_BG, BLUE, 1.8, 14)
rect(1336, TOP, 280, BOT - TOP, GREY_BG, "#d7dce3", 1.2, 14)

# ================================================================ left: agents + prompt
text(40, 92, "智能体（模型）", 17, INK, "bold")
rect(40, 108, 128, 54, CARD, "#94a3b8", 1.4)
text(104, 131, "Agent A", 14, INK, "bold", "middle")
text(104, 150, "如：财务", 12, MUTE, anchor="middle")
rect(180, 108, 128, 54, CARD, "#94a3b8", 1.4)
text(244, 131, "Agent B", 14, INK, "bold", "middle")
text(244, 150, "如：报告", 12, MUTE, anchor="middle")
text(174, 184, "多个智能体共用一个 Host", 12, MUTE, anchor="middle")

text(40, 222, "模型每一步看到的提示词", 14, INK, "bold")
rect(40, 234, 268, 48, CARD, "#cbd5e1")
text(54, 255, "系统提示 + 工具目录", 13, INK, "bold")
text(54, 273, "目录来自 M1", 12, MUTE)
rect(40, 288, 268, 48, CARD, "#cbd5e1")
text(54, 309, "对话历史", 13, INK, "bold")
text(54, 327, "用户提问、工具调用与结果", 12, MUTE)
text(40, 356, "↑ 只追加不改写，prompt cache 一直命中", 12, MUTE)
rect(40, 372, 268, 64, ORANGE_BG, ORANGE, 2)
text(54, 398, "运行时附加块", 14, ORANGE, "bold")
text(54, 420, "每步重算，只挂末尾、不进历史", 12, ORANGE)

line([(174, 436), (174, 518)])
rect(40, 520, 268, 180, CARD, PURPLE, 1.8)
text(54, 546, "模型决策", 14, INK, "bold")
text(54, 574, "附加块里有值 → 直接用", 13, GREEN, "bold")
text(54, 594, "省掉“调用 + 读结果”一整轮", 13, GREEN)
text(54, 626, "给出最终回答 → 本轮结束", 12, MUTE)
text(54, 688, "否则 → 发起工具调用", 13, INK, "bold")

# ================================================================ host
text(370, 92, "Host 缓存层", 17, BLUE, "bold")
text(476, 92, "位于模型与 MCP 服务器之间", 12, MUTE)
badge(700, 87, 1, BLUE)
text(718, 92, "状态存储：四类状态统一成条目，共用一张标签版本表", 14, INK, "bold")

stores = [
    ("M1", "工具目录", ["键：服务器 + 目录版本", "失效：目录变更、登出换人", "跨任务保留"]),
    ("M2", "读结果", ["键：工具 + 参数 + 身份", "失效：写操作改到其标签、过期", "易变、严格类的值不存"]),
    ("M3", "登录凭据", ["键：服务 + 账号 + 权限", "失效：过期、登出、被撤销", "快到期时提前续期"]),
    ("M4", "操作记录", ["键：操作 ID", "状态：完成 / 失败 / 结果未知", "结果未知的写，对账前不重发"]),
]
for i, (tag, name, rows) in enumerate(stores):
    x = 370 + i * 234
    rect(x, 108, 218, 122, CARD, "#93b4f5", 1.4)
    out.append(f'<rect x="{x}" y="108" width="218" height="34" rx="8" fill="{BLUE_SOFT}" stroke="none"/>')
    text(x + 12, 131, tag, 15, BLUE, "bold")
    text(x + 42, 131, name, 15, INK, "bold")
    for j, row in enumerate(rows):
        text(x + 12, 164 + j * 22, row, 12.5, SUB if j < 2 else MUTE)
    line([(x + 109, 230), (x + 109, 250)], BLUE, 1.4, arrow=False)

# tag version table
rect(370, 250, 920, 82, "#ffffff", BLUE, 1.4, 10)
text(386, 277, "标签版本表", 14, BLUE, "bold")
cx = 476
for label, w in [("srv:bank  v3", 108), ("tool:get_balance  v1", 164),
                 ("res:bank/balance/school  v2", 216), ("auth:alice  v1", 122)]:
    chip(cx, 261, w, label, "#eef2f7", INK, 24, mono=True, size=12)
    cx += w + 10
text(cx + 6, 277, "资源 / 工具 / 服务器 / 身份", 12, MUTE)
text(386, 315, "条目存入时记下所依赖标签的版本；任何一个版本变了，条目即失效 —— 判断有效只需比较几个整数，不维护反向索引",
     12.5, SUB)

line([(605, 332), (605, 352)], BLUE, 1.4, "4 3")
line([(1075, 332), (1075, 352)], BLUE, 1.4, "4 3")
text(613, 346, "有效性判定", 11.5, BLUE)
text(1083, 346, "有效性判定 · 写后版本 +1", 11.5, BLUE)

# ---- (3) decision path: partial disclosure
rect(370, 354, 470, 306, CARD, ORANGE, 1.6, 10)
badge(392, 378, 3, ORANGE)
text(410, 383, "决策路径：每次模型决策前，部分披露", 14, INK, "bold")
stages = [
    ("重查", ["用户明说“再查 / 最新” → 相关的值作废并重读",
              "只是重问同一件事：不重读，直接复用"]),
    ("预读", ["按当前问题与历史挑出要读的值，Host 替模型先读",
              "影子先行：先空跑只记录，猜中之后才真发请求"]),
    ("筛选", ["仍有效 ∧ 模型眼前没有 ∧ 与当前问题相关",
              "≤ 24 条、8 KB；凭据永不披露；附 M4 失败 / 未知操作"]),
]
for i, (name, rows) in enumerate(stages):
    y = 402 + i * 82
    rect(386, y, 438, 66, ORANGE_BG if i == 2 else "#fffaf0", "#f0c48a", 1.2)
    chip(396, y + 22, 52, name, ORANGE, "#ffffff", 22, size=12.5)
    text(460, y + 27, rows[0], 12.5, INK)
    text(460, y + 49, rows[1], 12.5, SUB)
    if i < 2:
        line([(605, y + 66), (605, y + 82)], ORANGE, 1.4)
# disclosure arrow -> runtime block
line([(386, 599), (337, 599), (337, 404), (310, 404)], ORANGE, 2.2)

# ---- (2) call path: intercept
rect(860, 354, 430, 306, CARD, GREEN, 1.6, 10)
badge(882, 378, 2, GREEN)
text(900, 383, "调用路径：拦截每一次工具调用，按顺序查", 14, INK, "bold")
checks = [("登录？", "M3 凭据", "用已存令牌，不发请求"),
          ("取工具目录？", "M1 目录", "用已存目录，不发请求"),
          ("做过的同一操作？", "M4 操作记录", "返回上次结果，不发请求"),
          ("仍有效的读？", "M2 读结果", "直接返回，不发请求")]
for i, (q, store, res) in enumerate(checks):
    y = 404 + i * 40
    text(880, y + 20, q, 13, INK, "bold")
    chip(982, y + 4, 92, store, "#eef2f7", SUB, 24, size=12)
    line([(1080, y + 16), (1098, y + 16)], GREEN, 1.6)
    text(1104, y + 20, res, 13, GREEN, "bold")
rect(876, 568, 398, 34, GREEN_BG, "#86c79b", 1.2)
text(888, 590, "都没拦下 → 带 M3 令牌发往服务器", 13, INK, "bold")
text(876, 626, "结果回写：读 → 存入 M2；写 → 所改标签版本 +1，记入 M4", 12.5, SUB)
text(876, 646, "写结果未知或未声明改了什么 → 整个应用的标签 +1", 12.5, MUTE)

# tool call lane: model -> (2)
line([(310, 684), (1075, 684), (1075, 662)], PURPLE, 2)
text(470, 677, "工具调用", 12.5, PURPLE, "bold")
text(532, 677, "（结果沿原路返回，追加进对话历史）", 12, MUTE)

# policy strip
rect(370, 704, 920, 38, "#ffffff", BLUE, 1.2, 8, "6 4")
text(386, 728, "策略参数", 13, BLUE, "bold")
text(446, 728, "TTL、披露预算与条数、预读开关、重问处理 …… 由离线回放 + 护栏 case 自动调参选定，在线运行时固定不变",
     12.5, SUB)

# ================================================================ server
text(1356, 92, "MCP 服务器", 17, GREEN, "bold")
text(1456, 92, "执行工具", 12, MUTE)
for i, (name, note) in enumerate([("tools/list", "目录版本变了才重拉"),
                                  ("登录 / 令牌", "到期前由 Host 续期"),
                                  ("读工具", "余额、订单、歌单 …"),
                                  ("写工具", "转账、下单；可能丢回包")]):
    y = 108 + i * 62
    rect(1356, y, 240, 50, CARD, "#a7d7b5", 1.3)
    text(1370, y + 22, name, 13.5, INK, "bold")
    text(1370, y + 40, note, 12, MUTE)
text(1356, 384, "Host 自己只发三种请求：", 12.5, SUB)
text(1356, 404, "取目录、预读、令牌续期", 12.5, SUB)
line([(1356, 424), (1596, 424)], "#d7dce3", 1, arrow=False)
text(1356, 448, "只有未被拦下的调用", 12.5, INK, "bold")
text(1356, 468, "才会到达这里", 12.5, INK, "bold")

line([(1274, 585), (1354, 585)], GREEN, 2)
text(1362, 580, "未命中的调用", 12.5, INK, "bold")
text(1362, 598, "读、写都在这里执行", 12, MUTE)
line([(1354, 632), (1292, 632)], LINE, 2)
text(1362, 628, "返回结果", 12.5, INK, "bold")
text(1362, 646, "成功 / 失败 / 结果未知", 12, MUTE)

# ================================================================ running example
EY = 778
rect(24, EY, 1592, 272, "#ffffff", "#d7dce3", 1.2, 14)
text(44, EY + 32, "运行示例", 16, INK, "bold")
text(118, EY + 32, "两个智能体共用一个 Host（银行场景）：标签版本如何决定“复用”还是“重读”", 13, MUTE)

steps = [
    ("Agent A：查学校账户余额", LINE,
     ["get_balance(school) 未命中 → 发请求", "结果存入 M2，记下标签版本"],
     "res:bank/balance/school  v0", "1 次请求（冷启动）", MUTE),
    ("Agent B：被问到同一余额", ORANGE,
     ["B 的对话里没有这个值", "附加块直接给出，模型不调工具就回答"],
     "标签仍是 v0 → 有效", "省 1 轮思考 + 1 次请求", GREEN),
    ("Agent B：向学校转账（写）", GREEN,
     ["未被拦下 → 服务器执行，M4 记“完成”", "只有这笔转账改到的标签版本 +1"],
     "res:bank/balance/school  v0 → v1", "旧余额失效，其余值照常可用", MUTE),
    ("再问余额 / 误重发同一转账", ORANGE,
     ["Host 预读新余额，放进附加块", "同一转账重发 → M4 返回上次结果"],
     "新值记下标签 v1", "不读旧值，不重复写", GREEN),
]
for i, (title, color, rows, tagline, outcome, ocolor) in enumerate(steps):
    x = 44 + i * 338
    rect(x, EY + 50, 316, 204, GREY_BG, "#d7dce3", 1.2, 10)
    out.append(f'<rect x="{x}" y="{EY + 50}" width="6" height="204" rx="3" fill="{color}"/>')
    badge(x + 30, EY + 76, i + 1, color if color != LINE else "#475569")
    text(x + 50, EY + 81, title, 14, INK, "bold")
    for j, row in enumerate(rows):
        text(x + 20, EY + 112 + j * 22, row, 12.5, SUB)
    chip(x + 20, EY + 150, 276, tagline, "#ffffff", INK, 26, mono=True, size=12, stroke="#cbd5e1")
    out.append(f'<rect x="{x + 20}" y="{EY + 196}" width="276" height="1" fill="#d7dce3"/>')
    text(x + 20, EY + 226, outcome, 13.5, ocolor, "bold")
    if i < 3:
        line([(x + 318, EY + 152), (x + 336, EY + 152)], LINE, 1.8)

# where the savings come from
bx = 1404
text(bx, EY + 66, "省在哪", 14, INK, "bold")
for i, (name, why, color, bg) in enumerate([
        ("服务器请求 ↓", "② 命中，Host 内答掉", GREEN, GREEN_BG),
        ("思考轮数 ↓", "③ 披露替代“调用 + 读”", ORANGE, ORANGE_BG),
        ("输入 token ↓", "少一轮，少重发一遍提示词", BLUE, BLUE_BG)]):
    y = EY + 78 + i * 60
    rect(bx, y, 192, 52, bg, color, 1.3)
    text(bx + 12, y + 22, name, 13.5, color, "bold")
    text(bx + 12, y + 41, why, 12, SUB)

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
       f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>' + "".join(out) + "</svg>")
open(sys.argv[1], "w", encoding="utf-8").write(svg)
