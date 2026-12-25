# 低 gap 主动学习：默认四算法

状态：已在 `src/organic_electrode/learning.py`（模型、特征、初始集、训练与交叉验证）和 `src/organic_electrode/workflow.py`（分支轮次、共享 DFT、恢复与报告）实现，并有模拟器端到端测试 `tests/test_pipeline.py`。

## 默认行为与用户覆盖

分子构建完成后的默认筛选方式为主动学习，目标为最小化已验收的有限模型 HOMO–LUMO gap。用户未给出 `algorithms` 时展开为下列四种；用户给出非空算法列表时只运行其选择，不追加其他算法。空列表是配置错误，不代表默认。未知或重复算法被拒绝，不能静默替换。

| ID | 模型 | 实现参数（`learning.PARAMETERS`） |
| --- | --- | --- |
| `ridge` | Ridge | alpha=10；连续描述符只在训练折内标准化 |
| `tanimoto_krr` | 混合核岭回归 | alpha=0.1；0.8×Tanimoto 指纹核 + 0.2×描述符 RBF；gamma=1/8；描述符训练折内标准化 |
| `random_forest` | 随机森林 | 384 树、bootstrap=true、max_features=0.7、min_samples_leaf=2、seed=12020 |
| `extra_trees` | Extra Trees | 384 树、bootstrap=false、max_features=0.7、min_samples_leaf=2、seed=12020 |

特征使用完整封端产物图的 Morgan 指纹（2,048 位、半径 2、包含手性）拼接 8 个连续描述符：分子量、MolLogP、TPSA、HBA、HBD、可旋转键数、芳香环数、sp3 碳比例。不使用 DFT 轨道、DFT 几何或目标值作为结构特征。树间离散度不是已校准的置信区间；当前选样是贪心最低预测 gap，不是不确定性驱动。

## 起始集与轮次

通用任务可显式提供 `initial_samples`、`batch_size`、`max_rounds`；也可以省略 `initial_samples`/`batch_size` 或写 `"auto"`，由引擎根据**实际生成并完成几何准备的候选数 N** 自动调整初次计算/初始训练集与每轮批量：

- `initial_samples`（auto）：N = 10 时取 10；N > 10 时取 `min(max(10, ceil(0.40*N)), N-1)`，再由 `budget.max_job_submissions` 封顶（至少 10，否则报错说明无法训练）。即小候选库使用较小的初始训练集，大候选库按约 40% 初始/至少留 1 个候选供主动选样。
- `batch_size`（auto）：`max(1, min(10, ceil(0.10*N)))`。
- 解析阶段 `config.resolve` 先按 `budget.max_candidates` 给出暂定值并标记 `initial_samples_policy`/`batch_size_policy = "auto_from_candidate_count"`；`prepare` 在 `build` 后按实际 ready 候选数重算并写入 `state["screening_effective"]`、`screening-report.json`、`prepare` 输出与 `report.md`。用户显式给出的数字保持 `explicit` 策略，仍须 >=10 且不超过候选数与提交预算。
- 若实际候选数 <10，主动学习无法训练，应报告并请用户增加候选数。

无额外历史标签时，首轮按完整产物指纹最远点采样（deterministic farthest-first Tanimoto）选共同初始集并先算 Gaussian。至少要求 10 个有效标签；`initial_samples` 必须 >= 10。

每轮流程（`oea advance`）：

1. 所有分支共享初始集；每个分支按“共同基线 + 本分支此前选中的已验收标签”独立训练，用 `GroupKFold`（最多 5 折）做分组交叉验证并生成指标。
2. 每个分支对本分支尚未选中的候选预测，按预测 gap 升序、ID 升序取 `batch_size` 个，写入 `branch.rounds`，并保存 `branches/<algorithm>/round_NNN/{metrics,predictions,batch,training-labels}.json`。若终态失败使共同初始集中可用分子少于 `initial_samples`，`advance` 会用确定性最远点从未选中且 ready 的候选补足初始集（受总构建数与剩余提交预算限制），写入 `baseline` 与 `baseline_history` 并返回 `waiting_for_dft`。
3. 所有分支的待算候选并集去重后提交 Gaussian；其他分支算过的候选在本分支仍可参与排名，只有被本分支选中时才把其标签纳入本分支训练集。
4. 所有分支当轮所需标签验收完成（或终态失败已记录）后进入下一轮；达到 `max_rounds`、候选耗尽或无预测时该分支完成，最终重训并保存 `branches/<algorithm>/final/`。
5. 当所有分支完成时状态为 `complete`。

最小训练条件：至少 10 个有效标签且至少 2 个独立分组（`cv_group` 由单体骨架分组）。不满足时抛出 `insufficient_training_data` / `insufficient_training_groups`，不输出虚假分数，也不自动切换为全量 DFT。

## 分组规则

`build()` 计算每个产物通过所有来源路径共享的单体骨架：固定 A 时按 B 骨架分组；固定 B 时按 A 骨架分组；双变量时按其中一侧骨架分组并通过共享骨架连通分量合并组，`cv_scope` 记录 `held_out_<axis>_scaffolds_other_component_may_be_shared`。报告保留分组信息，不只给一个误差数字。

## 预算、失败与停止

- 计算预算按去重后的新作业尝试计数，包含初始计算和续算（`max_job_submissions`）；并发受 `max_concurrent_jobs` 限制；每分子重试受 `max_retries_per_molecule` 限制。
- 提交前检查本轮待提交并集与剩余预算；预算不足时保存待提交清单并暂停，不偏向先遍历的分支。
- 同协议已验收标签可直接复用（共享 DFT）；不同计算协议不得混用标签，任务摘要变化必须新建运行。
- `screening.failure_policy` 当前唯一支持 `global_shared_infeasible`：各分支的训练标签与预测保持分支本地（仅本分支选中过的成功标签进入训练），但共享去重 DFT 尝试与**全局**终态失败（不可行）集合——某分支确认失败的对象会从所有分支候选池排除。若论文声称算法完全独立，必须把该共享可行域条件与成本口径写清楚。
- 终态失败（非 `opt_step_limit` 的拒绝，或重试次数耗尽的 `opt_step_limit`）从所有分支待算/训练中排除并保留在拒绝表与报告中；`opt_step_limit` 且仍有重试额度时可由 `restart` 用日志中最后已验证几何续算。`submission_unknown` 必须先 `reconcile` 才能继续。
- 停止条件：达到最大轮数、候选耗尽、预算用尽或用户停止。默认不凭一个“足够小”的 gap 自动终止整个研究。

## 输出与解释

`report()` 生成：

- `labels.csv`：按 gap 升序的已验收 DFT 标签（含 HOMO/LUMO Hartree、gap_eV、protocol_id、minimum_verified、log 摘要）。
- `round-comparison.json`：对象 `{failure_policy, rounds, global_cost, branch_cost}`；`rounds` 含各算法每轮选中数、已验收数、预测 MAE、批次中最低实测 gap；`global_cost` 含 `unique_molecules_attempted`、`unique_attempts`、`accepted_unique`、`failed_unique`、`failed_attempts`、`retried_molecules`；`branch_cost` 每分支含 `logical_queries`、`accepted_owned`、`failed_owned`、`shared_labels_used`。
- `report.md`：阶段、标签/提交/拒绝计数、算法列表、有效主动学习规模（`Active learning sizes`）、失败策略与全局成本、分支成本表、`Active learning rounds` 表（每轮选中 ID/预测 gap/验收数/MAE/最低 gap）、实测 gap 排名表、拒绝尝试表，以及科学限制说明。
- `screening-report.json`：`prepare` 写入的有效 `initial_samples`、`batch_size`、`max_rounds`、`ready_candidates` 与策略（auto/explicit）。
- 分支目录中的 `metrics.json`、`predictions.json`、`training-labels.json` 等：保留预测与实测分离的证据。

预测和实测必须分开报告；未做频率计算时 `minimum_verified=false`；有限模型轨道 gap 不是聚合物带隙或电极性能测量。算法比较不能仅凭不同训练集上的误差宣布胜者，应展示共同起点验证与逐轮前瞻结果。
