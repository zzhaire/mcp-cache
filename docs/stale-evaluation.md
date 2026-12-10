# 不确认方案的交付与答案评测

2026-12-08 修复方案。主方法保留 `unified_team` 的
`session.confirm_sign_in: never`。调参默认 `--guard-mode off`，错误仅记录，
不作为候选淘汰条件；`--guard-mode on` 供显式对照使用。

## 两条完整 runner 路径

`scripts/wording_eval.py` 的 schema v2 使用相同 Host 执行路径：

- `reference`：固定参考调用顺序，最终答案从实际收到的工具返回中构造。
  用于衡量该调用轨迹上的交付错误、答案错误，不能当作真实模型的错误率。
- `sim`：信任 Host、可以跳读的脚本智能体。其最终答案预先计算，
  因此 `answer_accuracy_measured=false`，只报告实测交付错误和效率估计。

旧 `run_gold` 是 access-stack 机制回放，不执行完整 runner 的轮初刷新和发布。
旧 schema 的 `gold` 与 `sim` 不能作为只改变智能体、其他过程相同的对照。
旧结果保留，不用新结果覆盖。完整真实模型运行需显式启用
`./run smoke --shadow-verify ...` 或 `./run full --shadow-verify ...`，
并读取 `delivery`；未启用审计时 `shadow_stale=0` 不代表测得零错误。
评测器额外读取真值，不计入方法请求数；墙钟耗时包含评测工作，不用于
与关闭审计的旧运行直接比较延迟。

## 修复内容及代价

明确要求重查时，`reasked` 同时清除当前问题允许发布的历史读取。
这覆盖无参数工具、短问题，以及跳过中间读取而未更新问题历史的情况。
无参数工具目前总能被发布，所以显式重查可能清除多项无参数读取，
带来额外读取请求。这是明确重查时的刷新，不是恢复每轮登录确认。
普通复问仍遵循原来的 `renew_reasked: recheck`，静默变化与吊销可能造成错误。

## 计数约定

- `stale_values_cases / audited_runs`：发生过时值的案例比例。
- `stale_values / audited_deliveries`：按交付事件统计的过时值次数；
  同一值多次发布会分别计数，不能当作多个独立案例。
- `after_revocation`：吊销后仍交付的次数，与过时值分开。
- `wrong_answer_cases / answer_measured_runs`：至少答错一轮的案例比例。
- `wrong_answers / answers`：答错轮数比例，仅对实测答案有效。
- `audit_check_failed`：无法取得真值的检查；不能默认为正确。
- `audit_unknown_runs`、`execution_failed`：未测或未成功执行，保留分母，
  不静默删除。没有实测答案或审计时，对应计数为 `null`。

`ours.autotune` 的 dev、guard、heldout 报告保存具体记录和数量，
不再用模拟器预填的答案判断正确性。执行失败不能通过丢弃失败案例
得到更好的效率分数；有失败的候选效率分数不可用。

## 复跑

```sh
python scripts/wording_eval.py --policies team --workers 8 --out results/wording-eval-v2.json
python scripts/wording_eval.py --policies team --manifest data/tune-guard-cases.json --out results/guard-observations-v2.json
python -m ours.autotune --cases data/lab-team-dev-cases.json --guard data/tune-guard-cases.json --guard-mode off --start unified_team --name team-observed
```

每条运行保存代码、任务、方法策略及 scheduler 策略哈希；报告另存脚本哈希
及完整 scheduler 配置。schema v2 输出为新文件。仅执行错误导致脚本非零退出，
过时值、吊销后交付和答错不作为终止条件。当前复跑属于故障诊断，
包含此前已检查的留出案例，不是新的未见留出评估，也没有据此重新调参。

## 脚本预算与完成状态

模拟器此前硬编码每轮 16 步。长参考解可能超过这一上限；runner 会记录
`budget_exhausted=true`，但 `status` 仍可能是 `completed`。脚本智能体的
内部轮次没有跟随 runner 跳转，会在下一轮继续上一轮的解题过程。
因此仅检查 `status` 会把截断、错位的轨迹混入正确性与效率统计。

两条无模型路径现在使用相同的、按任务参考步骤数计算的预算：
`max(16, max(3 * len(turn.steps) + 4))`，为每步的一次登录恢复与重试留出空间。
仍耗尽预算时记为执行失败，固定参考答案不算作完整测量。实际模型实验的
16 步配置没有改变，不能直接把两种预算下的效率数混合。

本次先用 32 步运行固定参考路径，5 个明确重查案例答错；相同上限下
无缓存对照也在相同案例错位，10 次复查均有 `budget_exhausted=true`。
这批中间结果保留为截断诊断记录，最终结果必须使用修复后的预算。

旧 `configs/freeze.json` 在本次修改前已有 20 处差异，本次新增
`ours/publication.py` 这一处算法文件差异。保留旧冻结文件，以独立版本清单
记录此次诊断快照，不把原工作区中其他修改一起重新标为已冻结。

## 完整执行后的诊断结果

2026-12-08，在保持 `confirm_sign_in=never`、护栏只记录的条件下，
244 个不同任务各执行两种脚本，共 488 次，无执行失败、预算耗尽或审计失败，
登录确认请求为 0。71 项针对性测试通过。

| 场景 | 固定参考调用：过时案例 | 固定参考调用：答错案例 | 跳读模拟：过时案例 |
| --- | --- | --- | --- |
| 外部值变化，明确重查 | 0/119 | 0/119 | 0/119 |
| 外部值变化，普通复问 | 119/119 | 119/119 | 119/119 |
| 吊销测试子集 | 0/6 | 0/6 | 0/6 |

普通复问的固定参考路径共有 238 次过时交付，238 个被评分答案中 119 个错，
即每个案例两轮附加问题中的变化后那一轮答错；跳读模拟有 119 次过时交付，
其最终答案正确率未测。原 16 例护栏子集中的过时及吊销后交付均为 0。
这些是外部变化压力条件下的无模型诊断，不是全部任务或真实模型的总体错误率。
旧记录中的普通复问 106/119 在修正脚本截断后成为 119/119，应使用后者。
