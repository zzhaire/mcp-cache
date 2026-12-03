# Host 侧工具结果缓存：经典系统已有机制，智能体文献尚无授权感知的缓存

更新：2026-12-03。用途：改进 `unified` 的设计，并为 ACL 2027 论文的相关工作和评测方法提供引用。

## 摘要

我们的 Host 缓存 MCP 工具结果，把仍然有效的读取结果以附加块的形式放进模型上下文。真实模型试跑暴露了六个问题：登录可能被服务器静默吊销；提前读选多少、选哪些；写之后刷新哪些读；附加块让每轮输入变长；有的模型不用已有结果、照样重复调用；以及只比 token 总量会奖励提前放弃的一方。本报告检索了 2023–2026 年的 LLM 智能体文献，以及缓存一致性、HTTP/OAuth 标准、预取理论和评测统计的经典工作，共核实约 70 项来源。主要发现有三点。第一，在已核实的智能体文献里，没有一篇处理授权或吊销下的工具结果缓存；MCP 规范 2026-07-28 版新增的缓存工具也只覆盖列表和 `resources/read`，不覆盖 `tools/call`，也不涉及吊销。这是我们可以主张的空白。第二，各个问题在经典系统里都有成熟机制可借：条件重验证和租约、按期望收益并带反馈的预取、写后惰性失效、稳定前缀配合提示缓存。第三，评测上已有共识：成本必须和正确性一起报，"每个正确答案的成本"能直接消除提前放弃带来的偏差，置信区间应按原始任务聚类计算。

## 1. 引言

试跑中，同一个缓存方法在 Claude Haiku 上省了 12% 的 token，在 gpt-6-luna 上几乎没省。差异来自多个机制叠加：每轮确认登录、提前读带来的额外请求、附加块的长度、模型是否信任已有结果，以及评测口径。本报告要回答五个问题：

- **RQ1（授权）**：服务器端可以吊销凭据时，现有系统如何保证缓存值仍然有效？各自要付出多少请求？
- **RQ2（预取）**：投机执行和预取怎样决定取什么、取多少？什么条件下划算？
- **RQ3（写后失效）**：怎样只失效或刷新受写影响的结果？依赖关系是声明出来的、推断出来的，还是运行时观察到的？
- **RQ4（上下文呈现与复用）**：怎样在不损失数值精度的前提下压小注入的工具结果？模型为什么会重复调用，Host 侧能做什么？
- **RQ5（评测）**：怎样把成本和正确性放在一起评，使"便宜地失败"得不到奖励？聚类样本的不确定性怎么报？

第 2 节说明检索方法，第 3 节给出分类，第 4–8 节逐个问题展开，第 9 节做综合讨论，第 10 节列开放问题，第 11 节逐一回答 RQ，并给出对我们方案的改进清单。

## 2. 方法

- **检索**：5 个检索视角并行，每个对应一个 RQ，各用两轮检索（先宽后窄），来源包括 arXiv、ACL Anthology、USENIX/ACM、IETF/OpenID 标准、MCP 规范和厂商文档。
- **核实**：每个视角只报告在本次检索中实际打开或搜到的来源。之后由另一个独立代理对 28 项关键来源再查一遍，结果见文末"引用核实"。
- **时间范围**：智能体相关文献取 2023–2026，经典系统不限年份。
- **纳入标准**：直接提供机制、数据或评测方法，并且能对照我们的问题。
- **排除**：无法打开或无法确认的来源一律不用，例如 OpenReview 上的 ToolCacheAgent，以及只拿到 403 的 Begum et al. 2026。

## 3. 分类

| 维度 | 经典系统（机制来源） | LLM 智能体文献（2023–2026） | 空白 |
|---|---|---|---|
| 授权下的有效性 | HTTP 私有缓存与条件请求、OAuth 自省与吊销、CAEP/CAE 推送、租约、AFS 回调 | 无 | **授权感知的工具结果缓存** |
| 预取 | 代价收益预取（Patterson）、阈值预取（Jiang & Kleinrock）、反馈调节（FDP） | Speculative Actions、PASTE、Speculative Macro Commit、AsyncLM、LLMCompiler | 按模型是否会使用来调节预取 |
| 写后失效 | memcache 租约与删除、TxCache 标签、Pequod/Noria、Redis 跟踪、增量视图维护 | TVCache、EffectWorld、Atomix | MCP 没有读写集注解 |
| 上下文呈现与复用 | 提示缓存（厂商文档） | 观察遮蔽、ACON、AgentDiet、Context-Folding；工具过度调用（SMART、OTC、When2Tool、CostBench） | 不训练模型、只在 Host 侧让模型复用已有值 |
| 评测 | 聚类自助法（Field & Welsh；Cameron et al.） | AI Agents That Matter、HAL、Cost-of-Pass、Efficient Agents | 缓存方法的成本-正确性联合评测 |

## 4. RQ1：授权下缓存值的有效性

经典做法可以排成一条"每次请求成本 ↔ 最坏暴露窗口"的谱系。

| 机制 | 来源 | 请求成本 | 吊销后的暴露窗口 | 需要服务器提供 |
|---|---|---|---|---|
| 每次复用前完整重读（我们的 `turn_ahead`：每轮、每个要展示的登录各读一次） | — | 每轮每个登录 1 个完整请求 | 同一轮之内 | 无 |
| 条件重验证（ETag/`If-None-Match`，未变返回 304） | RFC 9111；RFC 9110 §13.2.1 | 同样 1 个请求，但 304 没有正文 | 同一轮；吊销时得到的是 401 而不是 304 | ETag |
| 缓存自省结果或用短期令牌 | RFC 7662；RFC 7009；MCP 授权规范 | 有效期内 0 个 | 缓存 TTL 或令牌寿命 | 令牌 `exp` |
| 租约 | Gray & Cheriton 1989 | 每个租期 1 个 | 服务器遵守租约时为 0，否则为租期 | 租约语义 |
| 推送吊销（回调/事件流） | AFS 回调；OpenID SSF 1.0 与 CAEP 1.0；Microsoft Entra CAE | 稳态接近 0 | 推送延迟（Entra 公开写明最长 15 分钟） | SSF 发送端 |
| 工程上常见的折中 | IBM mcp-context-forge ADR-028（吊销状态缓存 30 秒）；initializ/forge PR #381（令牌缓存上限 5 分钟） | 低 | 30 秒到 5 分钟 | 无 |

几点观察：

- RFC 7662 明确说，缓存自省结果会"打开一个窗口，被吊销的令牌在窗口内仍可使用"，敏感场景应完全关闭缓存。这正是我们 `turn_ahead` 的立场，可以直接引用。
- 微软的 CAE 在已部署的系统里也存在最长 15 分钟的延迟，并把缩短令牌寿命形容为"钝器"。推送机制不能单独保证零窗口，要和"使用时被拒"或租约配合。
- MCP 规范：授权部分只要求服务器对无效令牌返回 401，没有吊销信号。2026-07-28 版新增的缓存工具里，`ttlMs` 只是"新鲜度提示，不是保证"；`cacheScope: "private"` 要求缓存不跨授权上下文共享；适用范围只有列表结果和 `resources/read`，不包括 `tools/call`。所以在现行 MCP 下，严格的安全保证只能靠 Host 自己向服务器确认。
- 在已核实的范围内，没有 LLM 智能体或工具缓存论文处理授权或吊销。Cortex（arXiv 2509.17360）和 LADS（arXiv 2611.00881）的摘要都没有提到授权。

## 5. RQ2：预取选多少、选哪些

| 工作 | 决策规则 | 报告的效果 |
|---|---|---|
| Speculative Actions（Ye et al., ICLR 2026, arXiv 2510.04371） | 按置信度从高到低加入分支，只要"命中概率的增量 × 收益 ≥ 单个分支的成本"就继续加；国际象棋实验只保留预测准确率超过 50% 的分支 | 下一步动作预测准确率最高 55%，时延最多降低 20%；在 τ-bench retail 上能预测 22–38% 的 API 调用 |
| PASTE（Sui et al., arXiv 2603.18897；v3 标题改为 Parallelizing Tool Execution and LLM Generation for Low-Latency Agent Serving） | 只考虑无副作用的调用，要求模式概率达标、预期收益达标、预算允许，再按单位资源的效用贪心排序 | 平均端到端时延最多降低 43.5%；Top-1 预测准确率 27.8% |
| Speculative Macro Commit（Liu et al., arXiv 2609.03236） | 先从轨迹中挖出常见动作链，草稿模型预先执行整条链，主模型的下一步和链的第一步一致才提交 | AppWorld 上总耗时降低 44.9%，任务完成率略降 |
| Speculative Interaction Agents（Hooper et al., arXiv 2605.13360） | 异步 I/O 加投机调用 | 云端模型加速 1.3–1.7 倍；3B 小模型要经过 SFT 才划算 |
| 经典：Informed Prefetching（Patterson et al., SOSP 1995）；Jiang & Kleinrock 1998；Feedback Directed Prefetching（Srinath et al., HPCA 2007） | 只在"概率 × 收益 > 随负载变化的成本"时预取；FDP 在运行时测量准确率、迟到率和污染率，动态调高或调低预取力度 | 运行时间降低 20–83%（Patterson）；比流式预取器好 13.6%（FDP） |

几点观察：

- 所有新近工作的决策规则都是"期望收益超过成本才取"，没有一个用固定上限。
- FDP 的反馈调节正好对应我们在 luna 上看到的现象：模型不用预取到的值，预取就成了纯开销。
- Speculative Interaction Agents 发现小模型要经过训练，投机才划算。这和 luna 的表现方向一致，但这是我们的类比，不是那篇论文直接验证的结论。

## 6. RQ3：写之后的失效与刷新

| 系统 | 依赖关系从哪来 | 粒度 | 写后怎么处理 |
|---|---|---|---|
| Scaling Memcache at Facebook（NSDI 2013） | 写入时声明要失效的键 | 键 | **删除而不是更新**（删除是幂等的；96% 的删除其实是空操作，代价很低）；用租约防止旧值回填 |
| TxCache（OSDI 2010） | 从查询计划推断 | 精确标签 `TABLE:KEY`，扫描用通配 `TABLE:*` | 按提交时间排序的失效流 |
| Pequod（NSDI 2014）；Noria（OSDI 2018） | 声明的缓存连接；数据流图 | 键区间或行级增量 | 大部分即时增量更新；部分来源惰性失效，下次读时再补 |
| Redis 客户端缓存 | 运行时观察每个客户端读了哪些键 | 键或前缀 | 按键推送失效；用"填充中"占位符防止读写竞争 |
| Apollo GraphQL 缓存 | 运行时观察每个查询读了哪些字段 | 字段 | 只重取依赖被改字段的活跃查询；`INVALIDATE` 只标记过时、不重取 |
| RFC 9111 §4.4 | 请求的目标 URI | URI | 不安全方法成功后必须失效该 URI |
| Blakeley et al. 1986；Levy & Sagiv 1993 | 静态判定 | 视图或查询 | 判定某次更新与某个视图无关，直接跳过 |
| TVCache（arXiv 2602.10986）；EffectWorld（arXiv 2610.35981）；Atomix（arXiv 2602.14849） | 完整调用历史；工具声明的读写集；执行时记录的读写足迹 | 调用前缀；资源 | 历史不匹配就不复用；用声明的读写集校验轨迹并合并调用；按资源提交 |
| MCP 工具注解（官方博客 2026-03-16） | 只有 `readOnlyHint`、`destructiveHint` 等四个提示，且不可信 | — | 没有读写集注解 |

几点观察：

- 业界共识是写后先失效、需要时再读，即时刷新是最贵的做法。
- 我们现在写后会主动重读，相当于对所有可能被问到的读都即时刷新。回放显示关掉它能省 23% 的请求，但会少跳 4 轮。经典系统的折中是：默认惰性失效，只对"很可能马上被再问"的读即时刷新，Apollo 的 `onQueryUpdated` 就是逐个查询决定要不要重取。

## 7. RQ4：上下文中的呈现，以及模型为什么重复调用

压缩注入的工具结果：

- 观察遮蔽（The Complexity Trap，arXiv 2508.21433）：把旧的观察换成占位符，成本降低约一半，效果和用 LLM 写摘要相当；摘要反而会让轨迹变长，也拿不到缓存命中。
- AgentDiet（arXiv 2509.23586）：删掉冗余和过期的内容，输入 token 减少 39.9–59.7%，性能不降。
- ACON、Context-Folding 和 LongLLMLingua 都是有损压缩，不适合模型要依据其中数值行动的场合。
- 提示缓存：Don't Break the Cache（arXiv 2601.06007）测得成本降低 41–80%，主要来自静态的系统提示；动态内容应放在末尾，中途改动前缀会让缓存失效。OpenAI 的提示缓存只认完全相同的前缀，且最少要 1024 个 token。Anthropic 的 context editing 清理旧工具结果时也会让缓存失效，所以文档建议一次清够量。
- Token Reduction Is Not Cost Reduction（arXiv 2607.12161）：压缩让工具输出 token 减少 38.4%，计费成本反而上升 6.8%，因为缓存的创建和读取主导了输入成本。

模型为什么会重复调用：

- 不知道自己已有的信息已经够用（SMART，ACL Findings 2025；Alignment for Efficient Tool Calling，arXiv 2503.06708）。
- 训练目标只奖励完成任务（CARE-PO，arXiv 2611.12125；The Tool-Overuse Illusion，arXiv 2604.19749）。
- 模型内部其实知道某次调用不必要，但没有据此行动；只靠提示词约束的效果很弱（When2Tool，arXiv 2605.09252）。
- 以相同参数重复调用在调用失败或结果为空之后更常见，主要出现在 Gemini-3-Flash 的逐步规划模式，其他模型不明显（Otani et al.，arXiv 2605.08477，正文 §4.5）。
- 重复调用（这里指调用成功之后又调一次，和上一条的失败后重试不是同一现象）和多余调用在 GPT-4o、DeepSeek-V3.1 和 Qwen3 上明显推高成本，在 Claude-Sonnet-4 上不明显（CostBench，arXiv 2511.02734）。这和我们看到的 luna 与 Haiku 的差异方向一致，我们的场景也是成功后重复。
- 放在上下文中间的信息利用得最差（Lost in the Middle，TACL 2024）；无关上下文会分散注意力（Shi et al.，ICML 2023）。

Host 侧（不训练模型）能做的：

- 把附加块放在缓存友好的位置，并且只追加、不改写。
- 只发变化的部分；结果已经在对话里的，只放一个指针。
- 模型重复调用时，由 Host 直接给出缓存值。我们已经这么做了，还会附上"与本轮之前相同、无新信息"的提示。
- 把空结果明确标成"确认没有"，可能减少因空结果引发的重试（依据是 Otani et al. 的观察，主要来自一个模型，属于推测）。
- 在上下文末尾放一句简短提醒。

## 8. RQ5：成本与正确性的联合评测

- **成本必须和正确性一起报**：AI Agents That Matter（arXiv 2407.01502）主张同时优化成本和准确率，用帕累托前沿比较，并同时报告美元成本和 token 数；HAL（ICLR 2026，arXiv 2510.11977）是在控制成本的前提下做的大规模评测。
- **每个正确答案的成本**：Cost-of-Pass（arXiv 2504.13359）定义为"单次尝试的期望成本 ÷ 成功概率"；Efficient Agents（arXiv 2508.02694）用它评估智能体。提前放弃只增加成本、不增加正确答案，因此会被这个指标惩罚，正好对应我们发现的偏差。
- **"两边都做对"的子集**：Fewer Tokens, Better Action（arXiv 2610.01939）只在两种方法都解出的实例上报调用数和 token。这是有先例的做法，但它是按处理后的结果挑出子集，存在选择偏差，只能作为次要分析，并且要报告子集大小。
- **效率结论容易依赖实验设置**：Rethinking the Evaluation of Efficiency Methods for Multi-Agent Systems（arXiv 2609.05933）发现，有些效率提升来自结构塌缩或工具通路被关掉。这和我们看到的"无缓存一侧声称工具不可用"很接近。Beyond Leaderboard Ranks（arXiv 2611.21515）发现，HAL 帕累托前沿上的大多数比较在统计上分不出高下。
- **聚类不确定性**：
  - Adding Error Bars to Evals（arXiv 2411.00640）指出，题目成组相关时，要用聚类标准误，可能比朴素估计大 3 倍以上，并建议做配对比较。
  - 样本少于几百时，基于中心极限定理的区间会严重低估不确定性（Bowyer et al., ICML 2025）。
  - 聚类数只有 5–30 个时，常规检验会过度拒绝，聚类自助 t 检验更稳（Cameron, Gelbach, Miller 2008）；整簇重抽样的自助法在常见模型下都是一致的（Field & Welsh 2007）。
  - NLP 领域的显著性检验规范见 Dror et al.（ACL 2018），统计功效分析见 Card et al.（EMNLP 2020）。

## 9. 综合讨论

1. **同一条原则贯穿 RQ1–RQ3：用小的确认代替大的重做。** 条件请求代替完整重读，失效标记代替即时刷新，期望收益阈值代替固定上限。我们现在的三处做法（每轮完整读一次来确认登录、写后即时刷新、固定的提前读上限）都处在这条谱系上"安全但偏贵"的一端。
2. **模型差异是一阶因素，不是噪声。** CostBench 和 Otani et al. 都报告了重复调用随模型差异很大，When2Tool 发现只靠提示词约束的效果很弱。所以缓存方法的收益应该按模型分开报，Host 也应该根据模型的实际行为调节预取，而不是假设模型一定会用附加块。
3. **省 token 不等于省钱。** Token Reduction Is Not Cost Reduction 和 Don't Break the Cache 都表明，提示缓存会改写成本结论。我们的附加块每轮都改写，可能在破坏模型服务商那边的前缀缓存。主表应把输入 token 分为命中缓存和未命中缓存两部分。
4. **我们的空白是真实存在的**：在已核实的范围内，没有智能体或工具缓存工作处理授权或吊销，而 MCP 现行规范也不提供这种保证。这可以作为论文的一个贡献点，但要写成"我们检索的范围内"。

## 10. 开放问题

- 怎样在只有 MCP 现行语义（没有 ETag、租约或推送）的情况下，把确认登录的成本降到每轮一次以下，同时让暴露窗口有上界？可能需要提出一个 MCP 扩展，例如在工具结果里带 `validUntil`，或允许条件调用。
- 怎样只靠观察来学到每个工具会影响哪些读（Atomix、Redis 跟踪那种思路），同时保证不出现过时值？
- 怎样从模型的实际行为（预取到的值有没有被用上）在线调节预取，并且跨模型都有效？
- 每轮改写的附加块和服务商的前缀缓存怎样兼容？

## 11. 结论与对我们方案的改进

**RQ1**：现行 MCP 下，严格的安全保证只能来自向服务器确认，`turn_ahead` 处在合理的一端。服务器支持 ETag 时，改用条件重验证能少传正文；支持租约或推送时，请求数可以降到每个租期一次。我们应该把"吊销后最多还会交出多久的旧值"作为显式参数，在论文里和省下的请求一起报。

**RQ2**：预取应该按期望收益超过阈值来决定，并用"取到的值有没有被用上"做反馈调节，而不是固定上限。现在的 3 应该只作为上界。

**RQ3**：默认写后惰性失效，只对很可能马上被再问的读即时刷新。没有读写集声明的工具，用应用级通配标签兜底。

**RQ4**：附加块应该稳定、只追加、放在适合缓存的位置；已经在对话里的结果只放指针。模型重复调用时由 Host 直接给值（我们已经在做）；把空结果标成"确认没有"。

**RQ5**：主指标改为"每个正确答案的成本"（token、请求数、思考轮数各算一个），两边都做对的子集和总量作为次要分析，置信区间按 26 个原始任务做聚类自助法。

### 改进清单（按收益和成本排序）

| 优先级 | 改动 | 依据 | 范围 | 验证方式 |
|---|---|---|---|---|
| 1 | 主表改用"每个正确答案的成本"，次要报"两边都做对"子集和总量；按原始任务做聚类自助法置信区间；输入 token 分开报命中缓存和未命中缓存 | Cost-of-Pass；AI Agents That Matter；Adding Error Bars；Field & Welsh；Token Reduction Is Not Cost Reduction | 出表代码，不在冻结范围内 | 拿现有 luna 和 Haiku 的结果重新出表 |
| 2 | 预取改为期望收益阈值加反馈：按工具统计"提前读到的值被用上"的比例，低于阈值就不取；模型总是重新调用时自动收紧 | Speculative Actions；PASTE；Patterson 1995；FDP | 调度器和 runner，要重记冻结 | 参考解回放，再用 luna 跑那 12 条 |
| 3 | 写后改为惰性失效，只对写后很可能被再问的读即时刷新 | memcache；Pequod；Apollo | runner，要重记冻结 | 参考解回放（之前关掉写后刷新：请求 −23%，少跳 4 轮） |
| 4 | 附加块改成稳定、只追加，结果已在对话里的只放指针；把空结果标成"确认没有" | Don't Break the Cache；Complexity Trap；AgentDiet；Otani et al. | 发布规则，要重记冻结 | 看命中缓存的输入 token 占比 |
| 5 | 登录确认保留 `turn_ahead`，新增"吊销暴露窗口"参数和租约变体，在 lab 服务器上模拟；论文里画出请求数和窗口的权衡 | RFC 7662；Gray & Cheriton；CAEP/CAE | 调度器和 lab，作为消融 | 参考解回放 |

## 参考文献

（每项都已在检索中打开或搜到，核实结果见下一节。）

**授权与一致性**

- Fielding, Nottingham, Reschke. RFC 9111: HTTP Caching. IETF, 2022. https://www.rfc-editor.org/rfc/rfc9111.html
- Fielding, Nottingham, Reschke. RFC 9110: HTTP Semantics. IETF, 2022. https://www.rfc-editor.org/rfc/rfc9110.html
- Richer. RFC 7662: OAuth 2.0 Token Introspection. IETF, 2015. https://www.rfc-editor.org/rfc/rfc7662.txt
- Lodderstedt et al. RFC 7009: OAuth 2.0 Token Revocation. IETF, 2013. https://www.rfc-editor.org/rfc/rfc7009.txt
- OpenID Foundation. Shared Signals Framework 1.0 (Final), 2025. https://openid.net/specs/openid-sharedsignals-framework-1_0-final.html
- Cappalli, Tulshibagwale. OpenID Continuous Access Evaluation Profile 1.0, 2025-08-29 (Final per OpenID Foundation press release, 2025-09-16). https://openid.net/specs/openid-caep-1_0.html
- Microsoft. Continuous access evaluation in Microsoft Entra. https://learn.microsoft.com/entra/identity/conditional-access/concept-continuous-access-evaluation
- Gray, Cheriton. Leases: An Efficient Fault-Tolerant Mechanism for Distributed File Cache Consistency. SOSP 1989.
- Howard et al. Scale and Performance in a Distributed File System. ACM TOCS 6(1), 1988.
- MCP Specification 2025-11-25: Authorization. https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization
- MCP Specification 2026-07-28: Caching utility. https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/caching
- IBM mcp-context-forge ADR-028: Auth Caching. https://ibm.github.io/mcp-context-forge/1.0.0-RC3/architecture/adr/028-auth-caching/

**预取与投机执行**

- Ye et al. Speculative Actions: A Lossless Framework for Faster Agentic Systems. arXiv 2510.04371.
- Sui et al. Act While Thinking: Accelerating LLM Agents via Pattern-Aware Speculative Tool Execution (v1); v3 title: Parallelizing Tool Execution and LLM Generation for Low-Latency Agent Serving. arXiv 2603.18897.
- Liu, Kundu, Beerel. Speculative Macro Commit. arXiv 2609.03236.
- Hooper et al. Speculative Interaction Agents. arXiv 2605.13360.
- Hua et al. Interactive Speculative Planning. ICLR 2025, arXiv 2410.00079.
- Gim, Lee, Zhong. Asynchronous LLM Function Calling. arXiv 2412.07017.
- Kim et al. An LLM Compiler for Parallel Function Calling. ICML 2024, arXiv 2312.04511.
- Zhang, Wornow, Olukotun. Agentic Plan Caching. NeurIPS 2025, arXiv 2506.14852.
- Zhai et al. ToolCaching. arXiv 2601.15335.
- Patterson, Gibson et al. Informed Prefetching and Caching. SOSP 1995.
- Padmanabhan, Mogul. Using Predictive Prefetching to Improve World Wide Web Latency. SIGCOMM CCR 26(3), 1996.
- Jiang, Kleinrock. An Adaptive Network Prefetch Scheme. IEEE JSAC 16(3), 1998.
- Srinath, Mutlu, Kim, Patt. Feedback Directed Prefetching. HPCA 2007.

**写后失效**

- Nishtala et al. Scaling Memcache at Facebook. NSDI 2013.
- Ports et al. Transactional Consistency and Automatic Management in an Application Data Cache. OSDI 2010.
- Gupta, Zeldovich, Madden. A Trigger-Based Middleware Cache for ORMs. Middleware 2011.
- Kate et al. Easy Freshness with Pequod Cache Joins. NSDI 2014.
- Gjengset et al. Noria: dynamic, partially-stateful data-flow. OSDI 2018.
- Redis. Client-side caching reference. https://redis.io/docs/latest/develop/reference/client-side-caching/
- Apollo. Refetching queries. https://www.apollographql.com/docs/react/data/refetching
- Blakeley, Larson, Tompa. Efficiently Updating Materialized Views. SIGMOD 1986.
- Levy, Sagiv. Queries Independent of Updates. VLDB 1993.
- Ji et al. The Case of Transparent Cache Invalidation in Web Applications. arXiv 2311.02384.
- Vijaya Kumar et al. TVCache. arXiv 2602.10986.
- Kovalenko, Redchych. Small agents should know what their tools do. arXiv 2610.35981.
- Mohammadi et al. Atomix: Timely, Transactional Tool Use. arXiv 2602.14849.
- Hungerford, Morrow, Chang. Tool Annotations (MCP blog), 2026-03-16. https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations/

**上下文与复用**

- Lindenbauer et al. The Complexity Trap. arXiv 2508.21433.
- Kang et al. ACON. arXiv 2510.00615.
- Xiao et al. Reducing Cost of LLM Agents with Trajectory Reduction (AgentDiet). arXiv 2509.23586.
- Sun et al. Scaling Long-Horizon LLM Agent via Context-Folding. arXiv 2510.11967.
- Jiang et al. LongLLMLingua. ACL 2024.
- Liu et al. Lost in the Middle. TACL 2024.
- Shi et al. Large Language Models Can Be Easily Distracted by Irrelevant Context. ICML 2023.
- Lumer et al. Don't Break the Cache. arXiv 2601.06007.
- Anthropic. Context editing docs. https://platform.claude.com/docs/en/build-with-claude/context-editing
- OpenAI. Prompt caching guide. https://developers.openai.com/api/docs/guides/prompt-caching
- Qian et al. SMART: Self-Aware Agent for Tool Overuse Mitigation. ACL Findings 2025.
- Wang et al. Acting Less is Reasoning More (OTC). arXiv 2504.14870.
- Xu et al. Alignment for Efficient Tool Calling of LLMs. arXiv 2503.06708.
- Sun et al. LLM Agents Already Know When to Call Tools — Even Without Reasoning. arXiv 2605.09252.
- Ye et al. CARE-PO. arXiv 2611.12125.
- Zeng et al. The Tool-Overuse Illusion. arXiv 2604.19749.
- Otani et al. Do Agents Need to Plan Step-by-Step? arXiv 2605.08477.
- Cemri et al. Why Do Multi-Agent LLM Systems Fail? arXiv 2503.13657.
- CostBench. arXiv 2511.02734.

**评测**

- Kapoor et al. AI Agents That Matter. arXiv 2407.01502.
- Kapoor et al. Holistic Agent Leaderboard. ICLR 2026, arXiv 2510.11977.
- Erol et al. Cost-of-Pass. arXiv 2504.13359.
- Wang et al. Efficient Agents. arXiv 2508.02694.
- Weinberger, Hozez. Token Reduction Is Not Cost Reduction. arXiv 2607.12161.
- Si et al. Fewer Tokens, Better Action: GPT-6 Astra Robot Agents with 14% Higher Success Rate but 65% Fewer Tokens. arXiv 2610.01939.
- Zhang et al. Rethinking the Evaluation of Efficiency Methods for Multi-Agent Systems. arXiv 2609.05933.
- Srinivasan, Menzies. Beyond Leaderboard Ranks. arXiv 2611.21515.
- Miller. Adding Error Bars to Evals. arXiv 2411.00640.
- Bowyer, Aitchison, Ivanova. Don't Use the CLT in LLM Evals With Fewer Than a Few Hundred Datapoints. ICML 2025, arXiv 2503.01747.
- Dror et al. The Hitchhiker's Guide to Testing Statistical Significance in NLP. ACL 2018.
- Card et al. With Little Power Comes Great Responsibility. EMNLP 2020.
- Field, Welsh. Bootstrapping Clustered Data. JRSS-B 69(3), 2007.
- Cameron, Gelbach, Miller. Bootstrap-Based Improvements for Inference with Clustered Errors. REStat 2008.

## 引用核实

- 5 个检索视角各自只报告了实际打开或搜到的来源，共约 70 项。
- 之后由另一个独立代理对其中 28 项关键来源再查一遍：23 篇 arXiv 论文都从 arXiv API 取了元数据和摘要，其中 6 篇读了全文，另外抓取了 5 个网页。
- 结果：26 项完全一致，2 项标题有出入，0 项找不到。
  - "Fewer Tokens, Better Action" 的完整标题更长，已改正。
  - PASTE 的标题在 v3 改了，已注明版本。
- 措辞已按核实结果收紧：
  - Otani et al. 的发现在正文里、不在摘要里，而且主要来自一个模型；
  - CostBench 所说的"重复调用"是指调用成功之后又调一次；
  - CAEP 的 Final 状态以 OpenID Foundation 的新闻稿为准。
- 未经独立复查的来源，以各检索视角的核实为准；其中 Gray & Cheriton 1989 和 Howard et al. 1988 只看到了摘要和二手总结。
