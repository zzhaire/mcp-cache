# ACL 画图交接 · MCP-Cache R6-J

当前中文版使用本目录的三张图。主实验和消融均以补充复核为主口径，旧版 `../figures/` 保留作历史记录。直接看 [4.2 主实验](main-supp.pdf)、[4.3 消融](ablation-supp.pdf)、[4.4 轨迹分析](reuse.pdf)。

## 系统图怎么画

以 [R6-J 主实验代码](../main/) 和 [策略锁](../main/lock.json) 为准。仓库根目录是 R2-E，实际实验由 [reproduce.py](../reproduce.py) 组装。主图建议画出客户端、模型、MCP Server 三个边界。模型和服务端保持不变。客户端维护 M1 工具目录、M2 读取结果、M3 鉴权会话和 M4 操作记录。

1. 用户提出问题后，客户端在模型决策前精简工具目录，按当前问题和状态选择可见的历史信息。见 [目录 render](../main/ours/catalog_render.py) 和 [主动披露](../main/ours/publication.py)。
2. 模型可直接回答，也可发起工具调用。调用进入客户端后，由 [访问路径](../main/exp_core/access.py) 和 [调度器](../main/exp_core/scheduler.py) 判断能否本地替答。将要求重新核验的读取画到远端路径。写入单列，避免暗示写请求能直接用旧读结果替答。
3. 结果返回后，客户端更新状态，结果进入下一次决策。沿 [runner.py 的 play](../main/exp_core/runner.py#L681) 检查循环。正式配置关闭预读。图中无须额外推理模型或让模型主动查询缓存的工具。

## 离线重画

在仓库根目录、已激活的 Python 虚拟环境下执行。依赖安装完成后，绘图只读取仓库内的文件，无需模型账号或原始轨迹。

```bash
python -m pip install -r docs/r6j/paper/requirements.txt
python docs/r6j/paper/draw.py
```

脚本先核验数据，再在本目录生成 PDF、SVG 和 PNG。SVG 保留可编辑文字，建议使用 DejaVu Sans。PDF 供排版。重新运行会覆盖同名图，请将手工修改版另存。

| 章节 | 脚本与数据 | 读图要点 |
|---|---|---|
| 4.2 | [main.py](main.py) · [逐例](../main/supplement-verified.csv) · [区间](../main/supplement-ci.csv) | 294 个配对任务，七个对照。成本节省率为 1 − R6-J / 对照，正确率差为 R6-J 减对照，单位为百分点。区间直接读取已发布的配对重采样结果。 |
| 4.3 | [ablation.py](ablation.py) · [逐例](../ablation/verified.csv) | 96 例，图中选取六组配置。条形为相对完整系统的成本增幅，正确率按评分项汇总。一次格式错误涉及 93 项。 |
| 4.4 | [aggregate.py](aggregate.py) · [reuse.py](reuse.py) · [绘图数据](counts.csv) | 左图按可避免读取次数计，右图按同一模板的 29 个明确重查轮次计。成功访问远端不能证明答案正确。 |

4.4 的 [每例计数](replay/cases.csv) 和 [汇总](replay/summary.csv) 中，hits 是本地替答，forwarded 是转发远端，两者之和为 verified。local 是决策前仅本地可见的证据数，含义不同。[重查明细](replay/recheck.csv) 每行一轮，方法列为成功远端读取次数，非零即计入分子。Full Static Cache 有 24 轮共 26 次仅本地替答，已从左图剔除。该目录支持复算作图统计，不含原始请求、回答或判定轨迹。
