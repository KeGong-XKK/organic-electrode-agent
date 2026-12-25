# E2E 测试报告（2026-12-25）

## 1. 真实 Gaussian 可用性检查

```json
{
  "which_g16": null,
  "which_g09": null,
  "C_G16W_entries": [],
  "C_g16w_entries": [],
  "home_Gaussian_entries": []
}
```

本机未发现可用的 Gaussian 可执行文件/许可（PATH 无 `g16`/`g09`，`C:/G16W`、`C:/g16w`、`~/Gaussian` 为空目录）。本次运行使用**明确标注的模拟执行器** `SIMULATED_GAUSSIAN`：它输出 Gaussian 格式日志供解析器验收，gap 由候选 ID 的 SHA-256 摘要生成（模拟值）。**这只验证“构建 → 日志验收 → 主动学习筛选”的流程连通性，不代表真实 DFT 结果、方法可靠性或材料性能。**

## 2. 任务与命令行步骤

- 模板：`diacid-diamine-amide-v1`（model `ab-amide-open-v1`，保留末端 COOH/NH2）
- 单体：A = 对苯二甲酸；B = 12 个二胺（8 个直链脂肪二胺 + 4 个芳杂环二胺）
- 连接来源：`connection_source = user_specified`（用户显式指定酰胺模板），evidence 已写入任务与 `resolution-report.json`
- `budget.max_candidates = 12`，`initial_samples = auto`，`batch_size = auto`（由 `prepare` 按实际 ready 候选数计算：`{"initial_samples": 10, "batch_size": 2, "max_rounds": 2, "ready_candidates": 12, "initial_samples_policy": "auto_from_candidate_count", "batch_size_policy": "auto_from_candidate_count"}`），`max_rounds = 2`，四算法默认，`failure_policy = global_shared_infeasible`

执行步骤（`e2e_result.json` 的 `cli_history` 保留原始命令与输出）：

1. `oea plan task.json --output run`（prepare_only）→ `planned`
2. 修改 `execution.mode = execute` 后同目录 `oea plan` → `execution_updated`（manifest `authorization_history` 记录 `[{'at': '2026-12-25T06:27:46.509930+00:00', 'from': 'prepare_only', 'to': 'execute'}]`）
3. `oea discover --run run` → counts `{'a': 1, 'b': 12}`
4. `oea build --run run` → candidate_count `12`, template `diacid-diamine-amide-v1`, funnel `{'pairs_considered': 12, 'pair_failures': 0, 'unique_products': 12, 'selected': 12, 'merged_duplicate_products': 0, 'truncated': True}`
5. `oea prepare --run run` → ready `12`, initial `10`
6. 模拟 Gaussian 作业提交/收集/推进/报告循环直到 `complete`（`advance` 返回 `complete`）

## 3. 结果摘要

- 候选分子数：`12`；构建合并重复母体对：`0`
- 验收标签数（模拟）：`12`
- 模拟提交尝试（去重分子数）：`12` 个唯一候选，`12` 次尝试
- 全局成本：`{"unique_molecules_attempted": 12, "unique_attempts": 12, "accepted_unique": 12, "failed_unique": 0, "failed_attempts": 0, "retried_molecules": 0}`
- 分支成本：`[{"algorithm": "ridge", "logical_queries": 12, "accepted_owned": 12, "failed_owned": 0, "shared_labels_used": 2}, {"algorithm": "tanimoto_krr", "logical_queries": 12, "accepted_owned": 12, "failed_owned": 0, "shared_labels_used": 2}, {"algorithm": "random_forest", "logical_queries": 12, "accepted_owned": 12, "failed_owned": 0, "shared_labels_used": 2}, {"algorithm": "extra_trees", "logical_queries": 12, "accepted_owned": 12, "failed_owned": 0, "shared_labels_used": 2}]`
- 状态：`complete`；`labels.csv` 行数（含表头）：`13`
- 输出目录：`.\e2e\simulated\run`（含 `structures/*.mol`、`inputs/*.gjf`、`jobs/`、`branches/`、`labels.csv`、`report.md`、`round-comparison.json`、`manifest.json`）

## 主动学习过程

- 初始集（farthest-first 多样性）：`10` / `12` 个候选（`initial-selection.json`），先完成第一批计算。
- 四个分支各自以共同初始集 + 本分支已选标签训练，做骨架分组交叉验证并预测未选候选，按预测 gap 升序选 `batch_size` 个：

| Algorithm | Round | Selected IDs (predicted gap eV) | Training labels | CV MAE (eV) | Final training labels | Final CV MAE (eV) |
| --- | --- | --- | --- | --- | --- | --- |
| extra_trees | 001 | M-c8713221ed48f10cfcba (1.681), M-e9f6ce18402dde6d3f65 (1.687) | 10 | 0.313 | 12 | 0.301 |
| random_forest | 001 | M-e9f6ce18402dde6d3f65 (1.652), M-c8713221ed48f10cfcba (1.689) | 10 | 0.289 | 12 | 0.270 |
| ridge | 001 | M-e9f6ce18402dde6d3f65 (1.585), M-c8713221ed48f10cfcba (1.595) | 10 | 0.325 | 12 | 0.317 |
| tanimoto_krr | 001 | M-e9f6ce18402dde6d3f65 (1.687), M-c8713221ed48f10cfcba (1.695) | 10 | 0.677 | 12 | 0.685 |

- 每轮选样与训练证据：`branches/<algorithm>/round_NNN/{batch,predictions,metrics,training-labels}.json`；最终重训：`branches/<algorithm>/final/`；全局/分支成本：`round-comparison.json` 与 `report.md`。

## 4. 结论与限制

- 流程层面：声明式模板构建、准备的 GJF/日志解析验收、共享 DFT 去重、四分支主动学习循环、失败策略成本报告、同目录授权转换与 manifest/模板来源记录均已跑通。
- 科学层面：本机无真实 Gaussian，模拟 gap 与分子结构无真实物理关系；不能据此宣称 DFT 方法有效、筛选优于基线或候选具有电极性能。真实部署前需在用户配置的 Gaussian 环境用同一任务先做小样本试算。
- 复现：运行 `python run_e2e.py`（在 `.\e2e\simulated` 目录）；原始结果见 `e2e_result.json`。
