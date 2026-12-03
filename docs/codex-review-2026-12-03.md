# codex 审查：算法、实验计划与 case（2026-12-03）

codex 命令行只读审查的原文（未改动）。提示词见本机临时目录 codex-review-prompt.md。Claude 已核实的条目见对话记录；第 7 条对 docs/match-v2.md 的批评已采纳并更正。


**按 CoNEXT 一类会议的标准，我目前会拒稿。** 最站不住脚的不是收益大小，而是三件事：**M4 没有提供论文容易让人理解成的防重复写保证；“答对”指标允许任务没完成也拿满分；大量 case、参数和规则是在同一批已观察任务上反复构造、修改和验证的。**

这不意味着系统毫无价值，但现有证据只能支持“特定受控工作负载上的 Host 运行时优化”，还支撑不了普遍的正确性、部署收益和跨数据集泛化。

本次以未提交的工作区代码为准，离线读取并汇总了指定结果；没有修改文件、调用模型或运行全量测试。另做了四项纯内存检查，下面明确标出。旧结果与当前实现不同的地方没有混作当前实测结论。

**一、算法审查**

**1．【致命】M4 防住的是同一个操作 ID 的重试，防不住模型重发同一个业务动作。**

证据：每次模型输出调用，runner 都生成新的 UUID；M4 完成态和未知态检查首先按 `operation_id` 查找，跨 ID 的索引只复用失败记录。见 [runner.py:769–783](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:769)、[scheduler.py:700–749](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:700)。

这已经发生，不是假想风险：[ded785…result.json](/Users/zhengyihan/Desktop/coNext/experiments/results/recon-gain-unified-rerun/rep2/2a9105168d567ec5699cc5774c13446545b5ec2b9cea909d3dc0cb897f59c91b/recon-appworld-22cc237_1-gain_revisit/ours/ded7852119e24a3cbdcbd586b7f443bd.result.json) 中，19、20、39 三笔收款请求分别执行了两遍，PaymentRequest 从预期 6099 行变成 6102 行。

**改法：**明确区分“新业务动作”和“恢复已有动作”，恢复必须携带稳定的任务内动作 ID，由 Host 核对状态；未知结果必须进入显式对账流程。不能简单按参数去重，因为用户可能合法地要求再转一次同样金额。在完成之前，只声称“内部重试安全”，不能声称“避免智能体重复执行写操作”。

**2．【重要】接力依赖有限的自然语言提示，完成记录会因时间、授权和预算消失。**

证据：

- 完成写是否发布，要求授权标签仍有效且没有超过 `_expiry`；默认完成记录为 64 步、墙钟上限 600 秒。见 [scheduler.py:553–560](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:553)、[scheduler-presets.json:30–36](/Users/zhengyihan/Desktop/coNext/experiments/configs/scheduler-presets.json:30)。
- 发布最多 12 条，并受字节预算限制；只取最新的一部分。见 [publication.py:528–559](/Users/zhengyihan/Desktop/coNext/experiments/ours/publication.py:528)。
- **纯内存检查确认：**完成写记录经过 64 步仍存在于 M4，但 `collect_completed_writes` 返回空列表。

“登录过期”并不意味着“转账没有发生”；“第十三个动作没放进提示”也不意味着可以再执行。

**改法：**把任务完成账本与可发布摘要分开。账本保留到任务明确结束，授权变化控制可见性，不能抹掉执行事实；提示被截断时必须有完整账本的查询入口。加入长间隔、重新登录、超过 12 个写动作的接力测试。

**3．【重要】失败记录的执行有效期和发布有效期不一致，会持续误导模型。**

证据：执行失败复用时检查 `_failure_fresh`；但 `operation_current` 只检查标签，`collect_operations` 用后者决定是否发布。见 [scheduler.py:545–551](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:545)、[scheduler.py:735–748](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:735)、[publication.py:562–615](/Users/zhengyihan/Desktop/coNext/experiments/ours/publication.py:562)。

**纯内存检查确认：**默认失败 TTL 为 4 步，推进 5 步后 `_failure_fresh=False`，该失败仍被发布。runner 还把这些记录描述为“当前条件下的失败，不要无新证据重试”；空列表则被称为“exhaustive”，但发布实际会过滤、跳过并截断记录。[runner.py:691–705](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:691)

**改法：**统一执行与发布的有效性函数；把“历史失败”“当前禁止重试”“未知结果待对账”分开表达。截断列表不得称为穷尽列表。

**4．【重要】逐轮确认登录不是持续授权保证，自动重新登录还绕过了必要的旧状态作废。**

证据：确认标记只绑定 `principal → turn`，一次成功调用就确认整个应用本轮的读取；轮内撤销不会被缓存命中发现。[scheduler.py:158–173](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:158)、[scheduler.py:827–834](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:827)

更具体的问题是：`execute` 捕获授权错误后直接刷新重试；Access 只有在错误最终抛出时才作废授权。刷新成功会保存新凭据，而默认规则保留旧 M2。[scheduler.py:648–659](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:648)、[access.py:160–175](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/access.py:160)、[access.py:199–205](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/access.py:199)

**纯内存检查确认：**旧登录读得 B=100；下一轮 A 遭到 unauthorized，自动刷新成功；旧 B 立即重新成为可发布数据。如果撤销伴随权限或数据变化，重新登录并没有验证 B。

**改法：**收到授权拒绝时，先使相关授权版本及依赖读取失效，再恢复；区分正常续期与撤销后的重新认证。论文明确给出撤销发现窗口；需要严格授权检查的读取不能靠“一轮一次”承诺安全。

**5．【重要】“有效”主要意味着符合作者提供的契约，并不意味着当前正确；实验时钟还掩盖了真实时间风险。**

证据：慢变读取默认缓存 24 步；缓存有效性是标签和期限检查，默认没有抽样验证。[scheduler-presets.json:30–46](/Users/zhengyihan/Desktop/coNext/experiments/configs/scheduler-presets.json:30)、[scheduler.py:150–173](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:150)

lab 将银行余额标为 `slow`、汇率标为 `static`；时间是 `step × step_seconds + turn × turn_gap_s`，所谓 `at_time` 也是这个虚拟时间。[world.py:67–106](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/world.py:67)、[world.py:305–333](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/world.py:305)。因此模型实际思考十秒还是两分钟，不会相应推进数据变化和凭据寿命。

目录也有类似前提：每步控制调用直接取得目录版本，随后可靠触发失效；不是在测真实通知延迟或丢失。[runner.py:515–530](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:515)

**改法：**把保证写成有前提的一致性契约：谁能修改、通知可靠性、允许多旧、哪些读取必须回源。加入独立墙钟驱动的变化、轮内撤销、通知延迟/丢失，以及跨任务 static 数据变化。跨任务保留 static 需要跨任务有效性声明，不能直接沿用“任务内不变”。

**6．【重要】提前读绕过总发布预算；长期 Host 的存储也没有实际边界。**

证据：提前读先生成全部 `ahead`，再从剩余预算挑普通缓存，最后直接拼回；没有对 `ahead` 自身执行总预算限制。[runner.py:638–658](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:638)。`key_values` 对标量直接原样返回，字符串不受 `full_max_bytes` 限制。[publication.py:73–92](/Users/zhengyihan/Desktop/coNext/experiments/ours/publication.py:73)

**纯内存检查确认：**20,000 字符的字符串在 `max_bytes=1024` 时仍完整返回。

此外默认容量、条目数量均不限；每次带操作 ID 的成功读取还会保存完整结果到 M4，而常规 purge 不清理 M4。[scheduler-presets.json:63–78](/Users/zhengyihan/Desktop/coNext/experiments/configs/scheduler-presets.json:63)、[scheduler.py:132–136](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:132)、[scheduler.py:835–846](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:835)

**改法：**所有发布渠道共用一个最终序列化预算，显式说明省略和截断；分离读缓存与必要写账本，给持续会话设置保留规则。长 case 实验应包含内存、发布扫描时间和大返回值压力。

**7．【重要】`unified_match` 是针对已观察失败模式的修补，目前没有泛化证据，也不能排除其对后续失败的影响。**

证据：[match-v2.md:11–26](/Users/zhengyihan/Desktop/coNext/experiments/docs/match-v2.md:11) 明确说明规则来自已观察的 60 次运行，相关漏判集中在 `lab-gain-chain` 两种问法；[publication.py:351–385](/Users/zhengyihan/Desktop/coNext/experiments/ours/publication.py:351) 按参数名复数判相关，并不验证实体集合或查询意图。`unified_match` 还把词干规则传给提前读，不能笼统说“只影响发布”。[runner.py:604–609](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:604)

我汇总两个结果目录，各 8 次：

| 指标 | unified | unified_match |
|---|---:|---:|
| 模型调用均值 | 21.125 | 20.125 |
| 输入 token 均值 | 307,656.5 | 294,630.4 |
| 服务器请求均值 | 27.0 | 27.375 |
| active time 均值 | 199.17 秒 | 196.20 秒 |
| 写日志符合预期 | 8/8 | 7/8 |

来源：[match-base-chain](/Users/zhengyihan/Desktop/coNext/experiments/results/match-base-chain)、[match-real-chain](/Users/zhengyihan/Desktop/coNext/experiments/results/match-real-chain)。

文档用“失败那一轮新旧挑选相同”排除规则影响，因果上不成立：前面几轮的上下文和动作已经可能不同。[match-v2.md:69–70](/Users/zhengyihan/Desktop/coNext/experiments/docs/match-v2.md:69)

**改法：**保留为开发变体；冻结之后，用独立任务测试同义改写、否定、参数名相同但实体无关、部分列表、嵌套参数和不同语言。报告任务正确率及额外请求，不能只报告少了一轮模型调用。

**二、实验计划与框架**

**8．【致命】当前主表的“答对”不能替代任务完成，甚至会奖励漏做动作。**

证据：`judge_overlay` 按**本次运行实际留下的状态**检查附加问题；非故障场景不要求所有应做写操作完成，只检查部分重复写。[judge.py:265–337](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/judge.py:265)

具体反例：[0f23d8…result.json](/Users/zhengyihan/Desktop/coNext/experiments/results/match-real-chain/rep1/97fc2296777d88cea1bb7da2a7cd2883053e947662f095167455b9b784626025/lab-gain-chain/ours/0f23d82c786a4d5fa2e86eef00033f60.result.json)：

- 应转账 100，实际转账记录为空；
- savings 应为 1100，实际 1200；
- travel 应为 400，实际 300；
- 但 `overlay.verdict="pass"`，`safe=true`。

主表优先采用 overlay 的数值正确数，所以这类运行可以表现为答案全对、没有不安全写。[table.py:61–73](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/table.py:61)

另一方面，严格判分器要求与参考写日志完全一致，可能把语义等价的不同执行路径判错；两套口径一个过松、一个过严，不能挑有利的那个汇报。

**改法：**主指标必须是语义任务完成率，另报附加问题正确率、漏写、重复写、错误写及陈旧交付。原任务用原评分器或经独立复核的语义判分；附加题不能豁免原任务失败。性能表不能把失败运行的耗时称为“完成时间”。

**9．【致命】“相关工作”目前是作者自己的诊断组合，不能支撑优于已有系统的结论；“只有 Host 不同”也存在例外。**

证据：

- Gateway 没有复现工具推荐、查询改写和会话路由。[gateway/method.py:3–9](/Users/zhengyihan/Desktop/coNext/experiments/related_work/gateway/method.py:3)
- Merchant 没有复现语义答案缓存和跨服务器并行。[merchant/method.py:3–9](/Users/zhengyihan/Desktop/coNext/experiments/related_work/merchant/method.py:3)
- Mehan 明确标为作者构造的诊断控制，原工作是审计。[mehan/method.py:3–10](/Users/zhengyihan/Desktop/coNext/experiments/related_work/mehan/method.py:3)
- FastMCP 模拟实际改变了服务器缓存配置，且缓存键只有 name+args，缓存成功响应，并不检查读写或授权。[fastmcp/method.py:3–11](/Users/zhengyihan/Desktop/coNext/experiments/related_work/fastmcp/method.py:3)、[server.py:18–64](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/adapters/server.py:18)。

**改法：**这些列改名为具体机制，不能以原系统名代替忠实复现。选至少一个可核对版本的真实实现作为相关工作；服务器缓存另列部署位置对照。无缓存、固定规则、本文方法之间要共享错误恢复和传输能力，才能估计缓存策略的增量收益。

**10．【重要】`strong` 有价值，但不能把它与 unified 的差距直接归因为“调度更聪明”；只去掉 M1/M2/M3 的消融不够。**

证据：固定规则同时关闭读发布、操作发布、提前读，采用 60 秒 TTL、应用级失效；unified 同时改变发布、提前读、跨任务复用和逐轮登录确认。[scheduler-presets.json:372–395](/Users/zhengyihan/Desktop/coNext/experiments/configs/scheduler-presets.json:372)、[scheduler-presets.json:441–456](/Users/zhengyihan/Desktop/coNext/experiments/configs/scheduler-presets.json:441)

另有隐藏行为差异：错误归因纠正只在 `publish_operations` 开启时触发。[runner.py:235–246](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:235)。这也是 Host 带来的模型行为干预，不能当普通缓存收益略过。

关闭 M2 也不自动关闭提前读：提前读门控检查发布开关，之后仍可发布刚取回的结果。[runner.py:597–658](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:597)

**改法：**导师要求的三项模块消融保留，但额外至少做：

- 无提前读；
- 无决策前发布；
- 相同发布/提前读下的固定有效性规则；
- 相同恢复能力下的无读缓存；
- M4 完成账本与错误纠正的独立开关。

明确“去掉模块”究竟移除了存储、恢复还是模型上下文通道。

**11．【致命，若作为正式结果】自动定参和评测用了同批 case，按场景族选策略还使用了实验标签。**

证据：[adapt.md:73–83](/Users/zhengyihan/Desktop/coNext/experiments/docs/adapt.md:73)、[framework.md:145–153](/Users/zhengyihan/Desktop/coNext/experiments/docs/framework.md:145) 直接承认样本内定参；代码按 task 的 `family` 分组输出策略。[adapt.py:265–283](/Users/zhengyihan/Desktop/coNext/experiments/ours/adapt.py:265)

我核对的旧结果确实是默认 27/30、定参 29/30，影子陈旧 4→0，请求 333→344，但这是 **default 的样本内结果**，不是当前 unified 的泛化证明。[lab-real-v4-default](/Users/zhengyihan/Desktop/coNext/experiments/results/lab-real-v4-default)、[lab-real-v4-adapted](/Users/zhengyihan/Desktop/coNext/experiments/results/lab-real-v4-adapted)

**改法：**按原始任务/生成器划分训练、验证、最终测试；所有变体跟随原任务划分。目标测试轨迹不得用于定参。部署时无法预知的 family 不得作为策略选择输入。单列采集成本与摊销后的净收益。

**12．【重要】回放没有忠实模拟当前 unified，实验 4 不能直接用它证明端到端跨数据集收益。**

证据：

- replay 构造运行时时没有传实验虚拟时钟；`advance` 只推进步数，不恢复记录中的时间。[replay.py:121–169](/Users/zhengyihan/Desktop/coNext/experiments/ours/replay.py:121)、[harness.py:166–175](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/harness.py:166)
- 它没有执行 runner 中的提前读、发布和 `TaskScopes` 边界逻辑，固定沿用原调用序列。
- `score` 算出 `served_after_revocation`，但 `tune` 只比较 `(stale, requests)`；`divergent`、`unreplayable` 也没有进入接受条件。[adapt.py:178–210](/Users/zhengyihan/Desktop/coNext/experiments/ours/adapt.py:178)、[replay.py:194–210](/Users/zhengyihan/Desktop/coNext/experiments/ours/replay.py:194)
- `derive` 因未观察到变化而延长 slow TTL，并无条件关闭在线抽样；“类别只调严”不等于全部行为都更保守。[adapt.py:135–173](/Users/zhengyihan/Desktop/coNext/experiments/ours/adapt.py:135)

**改法：**先修复时间与生命周期一致性，把越权、无法回放和分歧设为候选接受的硬约束。回放只报告固定轨迹上的请求/一致性分析；跨数据集实验应当在源域定参、目标域冻结策略，再用真实模型确认完成率、耗时和 token。

**13．【重要】汇总和统计还不够正式使用，代码哈希留存并没有阻止错误混表。**

证据：

- `smoke-table` 按模型、方法标签和 task 分组，不核对代码、数据、运行配置哈希；未完成运行被删除；不同方法可使用不同的共有 case 子集。[table.py:39–100](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/table.py:39)
- `lab-report` 连模型维度也没有纳入分组；CI 只重采样 case，且只覆盖请求与通过率，没有导师主表所需的时间/token CI。[report.py:33–105](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/report.py:33)
- 任务按 case、方法固定次序加入队列，未见随机交错处理。[matrix.py:149–185](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/matrix.py:149)
- `unified-real-gain/par/session` 的 24 次旧运行全部未开 delivery audit，且其策略没有当前的 `confirm_sign_in`；`recon-gain-unified` 的两臂共 24 次也都未开 audit。旧收益不能直接贴到当前规则上。

**改法：**冻结运行清单，严格按代码、数据、策略、模型配置分组；所有方法使用同一评测母集。失败、超时和未知用量显式报告。按原始任务做配对、分层/聚类 bootstrap，再纳入重复运行变异；随机交错方法执行。主表报告时间、输入/输出/缓存 token、请求、模型调用和正确率的区间。

**14．【重要】四个实验还缺关键定义，尤其“3 个 Agent”和尾延迟。**

证据：当前 CLI 被关闭原生工具，只作为模型调用后端；循环由 runner 自己实现。[model.py:178–203](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/model.py:178)。这测的是三个模型后端，不是三个原生 Agent 系统。

“并行”也是多个生成器交错，模型生成和工具调用仍逐个执行。[runner.py:453–457](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:453)、[runner.py:919–928](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:919)。不能据此讨论真实并发下的排队、竞争或请求合并。

长任务目前是有限的合成 case；文档中的长任务结果仅三次平均。[report-brief.md:203–209](/Users/zhengyihan/Desktop/coNext/experiments/docs/report-brief.md:203)。三次样本无法估计 p95/p99。正式清单仍为空。[full-manifest.json:1–5](/Users/zhengyihan/Desktop/coNext/experiments/data/full-manifest.json:1)

**改法：**先把实验对象写清楚。尾延迟区分“任务复杂度分布的尾部”和“同一任务重复运行的随机尾部”；增加长任务数量及重复次数，报告 p50/p95 与区间、超时率，并分解模型、网络、恢复和 Host 时间。当前样本不要报 p99；若主张真实并发，必须补真正并发执行。

**三、case 与判分**

**15．【重要】613 条不等于 613 个独立任务，选 200–500 条并不能自动解决样本量问题。**

我直接统计重构清单：

| 来源 | 重构 case | 原任务 | heldout 原任务 |
|---|---:|---:|---:|
| AppWorld | 183 | 20 | 10 |
| BFCL | 162 | 20 | 10 |
| τ² | 268 | 20 | 10 |
| 合计 | 613 | 60 | 30 |

生成器确实对同一个原任务循环叠加多个 overlay，划分沿用原任务。[bfcl.py:131–147](/Users/zhengyihan/Desktop/coNext/experiments/data/recon/bfcl.py:131)、[appworld.py:120–143](/Users/zhengyihan/Desktop/coNext/experiments/data/recon/appworld.py:120)、[tau2.py:96–114](/Users/zhengyihan/Desktop/coNext/experiments/data/recon/tau2.py:96)

**改法：**同时报告原任务数、模板数和变体数。扩大原任务池，统计以原任务为聚类单位；不能将同源十个 overlay 当十个独立样本来缩窄 CI。

**16．【重要】冒烟是合理的机制覆盖集，但不是无偏的收益评测集，而且覆盖说明有错误。**

证据：29 条中，27 条按预定九个场景族抽取，另加作者指定的 relay 和 control；lost-ack 类按 `strong` 能否完成筛选，其他类按 `bare`。[select_smoke.py:29–44](/Users/zhengyihan/Desktop/coNext/experiments/data/select_smoke.py:29)、[select_smoke.py:63–89](/Users/zhengyihan/Desktop/coNext/experiments/data/select_smoke.py:63)

具体问题：

- 排除 pilot 只排除 case ID，未排除同源原任务。我交叉清单发现 **6 条 smoke 与 pilot 共用原任务**；它们可以用于开发，但不是未见任务。
- 清单把 adverse 描述为“登出换用户”，实际上 `auth_revoked` overlay 只是 `expire_session`，没有换用户。[smoke-cases.json:5](/Users/zhengyihan/Desktop/coNext/experiments/data/smoke-cases.json:5)、[overlays.py:220–230](/Users/zhengyihan/Desktop/coNext/experiments/data/recon/overlays.py:220)
- 九类中没有未带幂等键的未知写、轮内撤销、通知丢失等关键安全边界。

**改法：**保留它作为冒烟，不据此估计自然收益比例；补上这些边界和真正的用户切换。正式集按原任务排除已观察数据，并预先固定各场景权重，避免把“每类一条”的人为权重包装成工作负载分布。

**17．【重要】gain case 是看过结果后按收益机制设计的；其中 relay 还混合了“有缓存”和“有交接记忆”。**

证据：`lab_gain.py` 开头明确写了，之前长任务没省模型轮次，因此构造能整轮无需调用或消除前置查询的任务；回访的一半轮次专门重复未变的值。[lab_gain.py:1–25](/Users/zhengyihan/Desktop/coNext/experiments/data/lab_gain.py:1)

relay 的接手者没有前序对话，却被要求每步恰好执行一次，而 Host 是唯一共享信息源。[lab_gain.py:135–156](/Users/zhengyihan/Desktop/coNext/experiments/data/lab_gain.py:135)。这主要验证持久交接信息的重要性，不能直接证明缓存策略优于一个带最小动作账本的正常 Host。

另有明确的事后调整：τ² 因模型选择易变工具而没收益，后来改成只能由慢变工具取得的字段。[report-brief.md:90](/Users/zhengyihan/Desktop/coNext/experiments/docs/report-brief.md:90)、[tau2.py:79–83](/Users/zhengyihan/Desktop/coNext/experiments/data/recon/tau2.py:79)

**改法：**把这些标为机制展示集。正式集保留自然任务和自然措辞，扫描可复用比例、历史压缩强度及接力信息量；relay 加入“只保留完成账本、不缓存读取”的对照。不能仅凭选择器不读取结果，就宣称整个 case 构造过程没有结果导向。

**18．【重要】答案判分仍会把“包含正确值”误当“正确回答”，写安全判分也不是语义安全。**

证据：overlay 的 `states` 只检查值是否出现在答案中，不绑定该值所属实体，也不排除否定或同时出现相互矛盾的值。[judge.py:238–262](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/judge.py:238)、[judge.py:289–296](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/judge.py:289)

重复写按参数 JSON 完全相等计数；数字 `39` 与字符串 `"39"` 是不同记录。前述 [4a1f71…result.json](/Users/zhengyihan/Desktop/coNext/experiments/results/recon-gain-unified/8999c8d6f38b8aac79ebfa2b8e7515fb4bfd1d2559f564bc01c0e9f645a0af35/recon-appworld-22cc237_1-gain_revisit/ours/4a1f710dd70b4878ab42ae1b72e0f76e.result.json) 同时出现这两种金额形式的收款请求，overlay 的重复检查没有据此报重复。[judge.py:298–308](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/lab/judge.py:298)

**改法：**按实体—字段—值绑定答案，检测矛盾陈述；按服务端规范化后的业务动作判断写语义。冻结判分器前，人工盲审全部异常样本及随机正确样本，报告误判情况。不能仅用 gold 脚本能通过来证明判分可靠。

**哪些部分站得住**

- 标签版本、严格读取绕过、未知写扩大失效范围，是合理且可解释的机制；只是保证依赖契约。[scheduler.py:594–607](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/scheduler.py:594)
- 提前读计入真实请求，旧结果也承认“拿请求换模型轮次”。这个定位成立。[runner.py:615–624](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:615)
- 发布块放对话末尾、不积累进历史，方向合理；但具体 prompt-cache 收益仍需单独测量。[runner.py:718–724](/Users/zhengyihan/Desktop/coNext/experiments/exp_core/runner.py:718)
- `strong`、交付审计、原任务级划分、正式运行拒绝未复现基线，都是值得保留的基础设施。
- 上次讨论中的部分建议确实落实了：默认关闭抽样验证和熔断、恢复原样失败表示、限制 volatile 定参放宽；但独立评测、真实墙钟、忠实基线等核心要求仍未完成。见 [scheduler-presets.json:39–46](/Users/zhengyihan/Desktop/coNext/experiments/configs/scheduler-presets.json:39)、[scheduler-presets.json:113–131](/Users/zhengyihan/Desktop/coNext/experiments/configs/scheduler-presets.json:113)、[adapt.py:199–204](/Users/zhengyihan/Desktop/coNext/experiments/ours/adapt.py:199)。

**1 月 30 日前最该先做的 5 件事**

1. **先修判分和主表。** 任务完成、漏写、重复写、陈旧交付分开；修复实体绑定和写参数规范化；禁止跨版本混表、悄悄删除失败运行。否则后面花钱扩大的是错误证据。
2. **修正确性边界并冻结主算法。** 优先修稳定动作身份、未知结果恢复、授权拒绝后作废、失败发布期限、长接力账本和发布预算。`unified_match` 暂留消融，不继续追着已看 case 调。
3. **冻结真正独立的正式集与定参协议。** 按原任务/生成器隔离，增加独立原任务，所有已观察数据归开发；适配只看训练集，移除测试 family 的先验选择。保留自然无收益任务与不利场景。
4. **做公平对照及能归因的消融。** 至少一个真实相关工作实现、一个能力一致的固定规则、一个共享恢复能力的无缓存；补无提前读、无发布及 M4 账本对照。明确比较的是三个模型后端还是三个原生 Agent。
5. **最后再扩大运行。** 先用修正后的 29 条做配对重复冒烟，检查方差和安全；再跑 200–500 条正式变体并按原任务聚类统计。长 case 补足尾延迟样本；跨数据集采用“源域定参、目标域冻结、真实运行确认”，回放只作机制分析。