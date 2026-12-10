# 组合族 `combo`：一例同时用上四块存储

2026-12-09 建。前一版的 case 集（`main-v2`）每例只标一块存储，M1–M4 各 33 例。
消融实验按族读"对角线"，结果是 M2 之外三块几乎看不出效果
（见 [smoke-v2-report.md](smoke-v2-report.md) 第 11、12 节）。根因不是算法，
是 case 的结构：

- **M1** 省的是"每轮一次工具清单"，所以收益与轮数成正比。旧 catalog 族平均 3.7 轮，
  其中 7/33 只有 2 轮，而中间还要插一次清单变更——理论上限就是 1 次。
- **M3、M4** 只有在"同一件事被再做一次"时才有收益。参考解会严格照 gold 重复，
  真实模型不会：M3 机会用掉 45%，M4 只用掉约 4%。
- 四块分在四组 case 上，每块的效果都要跨 case 比较，而 rep=1 的噪声是
  ±5 请求 / ±30% token——比效果还大。

`combo` 把四块放进同一段对话，重复都写进**用户轮次**里，所以不依赖模型愿不愿意重复；
消融变成同一例上的配对比较，噪声项直接消掉。

## 一例的结构

原始任务自己的轮次之后接 8 轮（`data/recon/overlays.py` 的 `combo` 段）：

| 轮 | 说话的人 | 问什么 | 考哪块 |
| --- | --- | --- | --- |
| 0 | worker | 全部探针值 | 填读取存储 |
| 1 | analyst（新对话） | 慢变值再问一次 | M2 |
| 2 | analyst | 必须现读的值 | M3（它第一次真发请求，要先登录） |
| 3 | reviewer（新对话） | 那个被拒的写，再做一次 | M3 + M4 记下拒绝 |
| 4 | session-c（新会话） | 同一个写，再做一次 | M3 + M4 重放 |
| 5 | reporting（新对话） | 同一个写，第三次 | M3 + M4 重放 |
| 6 | reporting | 慢变值 | M2 |
| 7 | reporting | 全部探针值 | M2 |

每个后来的 agent 有自己的对话（`agents=`），看不到前面的登录，也看不到前面的拒绝：
两样都只能从 Host 的存储里来。只有原任务同时提供慢变值（M2 能握住的）和一个
会被服务器拒绝的写（M4 能记住的）时才收这一例，否则这例只考三块。加 8 个填充工具和一次 `catalog_update`，
让"每轮清单"这件事有真实体量又不至于用清单字节淹没 token 数。

## 做这个族时量出来的六件事

1. **被拒的写要连着重复。** Host 记住一次业务拒绝只保留 `recovery.failure_ttl`
   步（`unified_team` 是 4），从记下时算，重放不续期。中间夹一轮读取，重复就超窗，
   M4 一次都不触发。改成三轮连着写之后，ttl=4 重放 1 次，ttl=8 起重放 2 次（上限）。
   所以把 `recovery.failure_ttl` 加进了离线调参的轴
   （`ours/autotune.py`；它在 `ours/scheduler.schema.json` 里本来就是 L2，
   一直在 RSI 空间内，只是调参器没走它）。
2. **一步里只放一个被拒的写。** 业务拒绝会让 Host 把这个写碰到的状态打上新版本
   （`invalidation.on_refused_write`），然后给**这一条**记录重新快照。同一步里的
   兄弟请求没有重新快照，于是三个拒绝互相作废，一个都重放不了。
   recon-bfcl-38（三个拒绝，0 重放）对 recon-bfcl-176（一个，重放成功）。
3. **`refused_again` 不够。** 它只问"原任务之后单独再发这一个调用会不会被拒"。
   同一步里前一个调用可能让后一个重新可行（BFCL 文件系统里 `cd` 之后 `rm` 就成了），
   隔几轮之后的状态也不一样。`_build` 现在要求参考解在那几轮**真的全被拒、
   什么都没提交**，否则这例不要（`refused_turns`）。`refused_retry` 族同样加了这个检查。
4. **M2 会吃掉 M3 的机会。** 后面的 agent 要的值如果发布块能答，它根本不发请求，
   也就不需要登录，M3 就没有机会。所以轮 2 专门问一个"必须现读"的值。
5. **后面的 agent 要被明确要求登录。** 交接和新会话的提示原本写"只有应用要求时才登录"
   （`SHARED` / `NEW_SESSION`）。活跑里模型照办：它先去读，发布块把读答掉了，
   没有任何东西因为缺会话拒绝它，于是它一次登录都不发，M3 完全不触发——
   6 例试跑的 ours 全部 `M3.cache_hits` 0，而参考解（它照 gold 登录）上 M3 是最大的一块
   （+50%）。所以 `combo` 用自己的提示 `COMBO_SHARED` / `COMBO_SESSION`：
   "用一个应用之前先登录"，和原任务第 1 轮本来的说法一致。登录调用发出去之后，
   到不到服务器是 Host 的事——这正是 M3 的机制。
6. **原任务必须有慢变值才收这一例。** 易变类（`volatile`）的值按设计每次都要重读，
   只有这类值的 case 里 M2 没有任何可握的东西——12 例 bfcl 里有 4 例关掉 M2 一点
   变化都没有，就是这个原因。所以 `combo` 的条件是 `probes and refused and slow`。

## 参考解上限（bfcl 12 例，`failure_ttl=8`）

关掉一块、别的不动，同一例配对比较请求数：

| 关掉 | 相对 ours | 每例中位 | 有收益的例数 |
| --- | --- | --- | --- |
| M1 | +65.9% | +73.0% | 12/12 |
| M2 | +15.7% | +27.3% | 8/12 |
| M3 | +73.5% | +72.7% | 12/12 |
| M4 | +13.0% | +15.8% | 12/12 |

旧的单族对角线（同样是参考解）是 M1 +7.7%、M2 +81–100%、M3 +19.6%、M4 +5.2%。
M1/M3/M4 提了一个量级；M2 在参考解上反而低，因为 M2 的真实收益走的是发布通道
（模型不再发那次调用），参考解照 gold 发请求，量不到这一块——活跑才量得到。
这是上限，不是活跑数字：参考解是完美 agent。

## 怎么跑

```
./run recon-build {appworld,bfcl,tau2}   # combo 族随之生成
./run sets-select                        # main-v3（heldout）/ smoke-v3 / tune-v3（dev）
python -m scripts.combo_estimate --cases data/tune-v3-cases.json   # 离线上限，不花模型
./run smoke --config configs/smoke-v3.json --model claude-haiku-5-5
./run full  --config configs/full-v3.json  --model claude-haiku-5-5
```

消融：四个臂都是 `ours` 加一块关掉，所以要给每个臂一个自己的 results 根目录，
否则它们会写进同一个 `ours/` 文件夹里互相覆盖：

```
for m in m1 m2 m3 m4; do
  ./run full --config configs/full-v3.json --manifest data/main-v3-subset-cases.json     --methods ours --model claude-haiku-5-5     --ours-policy-file configs/experiments/exp3-no-$m.json     --results-root results/combo-final/no_$m
done
```

出表用 `python -m scripts.combo_table results/combo-final`：它按 results 根下的
那一层文件夹认臂名，同一批例上配对算 token／轮数／请求，并把判分（加问的问题答对
几个、有没有过时或重复写、原任务是否全对）列在同一张表里。
`smoke-table` 不适合这里——它会把只差臂策略的几个 ours 变体并成一行。

## 三套集合的重叠，和它对相关工作对比的影响（2026-12-09 查）

| 集合 | 例数 | split | 和别的集合 |
| --- | ---: | --- | --- |
| `main-v3`（主表） | 33 | heldout | 和两个 dev 集**完全不重叠** |
| `tune-v3`（离线调参） | 12 | dev | — |
| `smoke-v3`（冒烟诊断） | 6 | dev | **全部 6 例都在 `tune-v3` 里面** |

后者不是偶然：[select_sets.py:427](../data/select_sets.py:427) 里冒烟和调参从
**同一个 dev 池、同一个顺序**各取前 N 个源任务（冒烟每数据集 2 个、调参每数据集 20 个），
所以冒烟必然是调参集的前缀。冒烟 profile 自己声明 `purpose: development_diagnostics`、
它的数字从不当结果报，所以这件事本身不算错——但**本页和 combo-results.md 里所有
6 例探针数字都落在调参集上**，只能当开发诊断看。

**主表是干净的**：33 例全是 heldout，调参器一例都没走过。

真正受影响的是**相关工作对比**。dev 池里一共 22 个 combo 例，
`tune-v3` 已经吃掉全部 12 个合格的；剩下 10 例是被
`eligible()` 挡掉的（一轮超过步数上限、第 1 轮超过 10 步、或者参考解没有缓存就跑不通），
不该拿来报结果。也就是说**开发集上没有未被调参碰过的 combo 例**。
而正式 profile 的门又拦下 4 个 `partial_adaptation` 的相关工作臂
（`exp_core/cli.py:84`），所以相关工作进不了留出集主表。

两条出路，二选一，是方法学决定不是工程决定：

1. 按"改写版复现"披露那 4 个臂、放开这道门，相关工作就能和主表同样在 33 例留出集上比——
   这是干净的比较。
2. 门不动，相关工作对比只在 `tune-v3` 的 12 例 dev 上报，并明写我们的配置是在这 12 例上调的。
