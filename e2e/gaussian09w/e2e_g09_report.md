# 真实 Gaussian 09W 小规模端到端测试报告（2026-12-25）

## 1. 测试性质与限制

- 使用本机真实 Gaussian：`F:/G09W/g09.exe`（Gaussian 09:  IA32W-G09RevC.01 23-Sep-2011），通过引擎 `Executor` 的 Windows `input_mode=file_args` 路径调用（`g09.exe input.gjf output.out`，`GAUSS_EXEDIR=F:/G09W`），每个作业 `%nprocshared=4`。
- **测试专用简化方法**：`HF/STO-3G`，`dispersion=null`，`solvation=null`，`Opt=(MaxCycles=30,Loose,CalcFC)`，`num_conformers=1`。这些设置只在本测试任务 `task.json` 中显式给出，用于加快端到端连通性验证；**没有修改引擎默认方法**。
- **真实使用要求**：正式任务的计算方法、基组、色散、溶剂与几何收敛标准必须来自用户明确指定或经过页码核实的参考文献（`resolution.explicit_overrides` / `quantum`），不得沿用本测试的 HF/STO-3G 简化方案作为科学结论；HF/STO-3G 的 gap 数值不具材料筛选意义。
- 模板：`diacid-diamine-amide-v1`（保留 COOH/NH2 端基），A = 草酸；B = 11 个小分子二胺（含脂肪、苯、吡啶、噻吩、呋喃、环己烷骨架）。
- 主动学习：`initial_samples="auto"`、`batch_size="auto"`（由 `prepare` 按实际 ready 候选数计算：`{"initial_samples": 10, "batch_size": 2, "max_rounds": 1, "ready_candidates": 11, "initial_samples_policy": "auto_from_candidate_count", "batch_size_policy": "auto_from_candidate_count"}`）、`max_rounds=1`，四算法默认；本地顺序执行（`max_concurrent_jobs=1`，每个作业 4 共享内存核）；每分子最多重试 1 次。
- 连接来源：`connection_source=user_specified`（用户指定酰胺模板与测试用简化协议）。

## 2. 命令行准备步骤

- `oea doctor --environment env.json` → `ready`（target `local_computer`，scheduler `none`）
- `oea plan task.json --output run` → `planned`
- `oea discover --run run` → counts `{'a': 1, 'b': 11}`
- `oea build --run run` → candidate_count `11`, template `diacid-diamine-amide-v1`, funnel `{'pairs_considered': 11, 'pair_failures': 0, 'unique_products': 11, 'selected': 11, 'merged_duplicate_products': 0, 'truncated': True}`
- `oea prepare --run run` → ready `11`, initial `10`

## 3. 真实 Gaussian 运行结果

- 状态：`complete`；Gaussian 运行总耗时约 `14.9` 分钟
- 候选分子数：`11`（唯一结构）
- 真实 Gaussian 验收标签数：`11`
- 提交尝试数：`12`；拒绝尝试：`1`
- 全局成本：`{"unique_molecules_attempted": 11, "unique_attempts": 12, "accepted_unique": 11, "failed_unique": 0, "failed_attempts": 1, "retried_molecules": 1}`
- 分支成本：`[{"algorithm": "ridge", "logical_queries": 11, "accepted_owned": 11, "failed_owned": 0, "shared_labels_used": 1}, {"algorithm": "tanimoto_krr", "logical_queries": 11, "accepted_owned": 11, "failed_owned": 0, "shared_labels_used": 1}, {"algorithm": "random_forest", "logical_queries": 11, "accepted_owned": 11, "failed_owned": 0, "shared_labels_used": 1}, {"algorithm": "extra_trees", "logical_queries": 11, "accepted_owned": 11, "failed_owned": 0, "shared_labels_used": 1}]`
- 输出日志：`run/jobs/<id>/attempt_001/<id>.out`；Gaussian 工作目录：`g09_work/`

## 主动学习过程

- 初始集（farthest-first 多样性）：`10` / `11` 个候选（`initial-selection.json`），先完成第一批计算。
- 四个分支各自以共同初始集 + 本分支已选标签训练，做骨架分组交叉验证并预测未选候选，按预测 gap 升序选 `batch_size` 个：

| Algorithm | Round | Selected IDs (predicted gap eV) | Training labels | CV MAE (eV) | Final training labels | Final CV MAE (eV) |
| --- | --- | --- | --- | --- | --- | --- |
| extra_trees | 001 | M-fb18e1c93ebda1b24cd8 (14.268) | 10 | 0.495 | 11 | 0.639 |
| random_forest | 001 | M-fb18e1c93ebda1b24cd8 (13.891) | 10 | 0.696 | 11 | 0.743 |
| ridge | 001 | M-fb18e1c93ebda1b24cd8 (13.978) | 10 | 0.511 | 11 | 0.549 |
| tanimoto_krr | 001 | M-fb18e1c93ebda1b24cd8 (9.432) | 10 | 4.083 | 11 | 4.307 |

- 每轮选样与训练证据：`branches/<algorithm>/round_NNN/{batch,predictions,metrics,training-labels}.json`；最终重训：`branches/<algorithm>/final/`；全局/分支成本：`round-comparison.json` 与 `report.md`。

### 验收标签（真实 HF/STO-3G 计算，仅为流程验证）

| Candidate | HOMO (Hartree) | LUMO (Hartree) | Gap (eV) | Log |
| --- | --- | --- | --- | --- |
| M-0045db755619647ace83 | -0.219930 | 0.207490 | 11.6307 | jobs/M-0045db755619647ace83/attempt_001/M-0045db755619647ace83.out |
| M-9eefe44e9434ee878c6b | -0.214980 | 0.213890 | 11.6701 | jobs/M-9eefe44e9434ee878c6b/attempt_001/M-9eefe44e9434ee878c6b.out |
| M-affa149f661229f5865c | -0.225490 | 0.209630 | 11.8402 | jobs/M-affa149f661229f5865c/attempt_001/M-affa149f661229f5865c.out |
| M-ac2fdfc6c0e24732e75e | -0.229360 | 0.206160 | 11.8511 | jobs/M-ac2fdfc6c0e24732e75e/attempt_001/M-ac2fdfc6c0e24732e75e.out |
| M-51b90b9d201a017df13d | -0.220100 | 0.217010 | 11.8944 | jobs/M-51b90b9d201a017df13d/attempt_002/M-51b90b9d201a017df13d.out |
| M-008bed536c6fcc1e813f | -0.228810 | 0.209360 | 11.9232 | jobs/M-008bed536c6fcc1e813f/attempt_001/M-008bed536c6fcc1e813f.out |
| M-53bcc7b6fb25c7fe6cd2 | -0.227440 | 0.215370 | 12.0495 | jobs/M-53bcc7b6fb25c7fe6cd2/attempt_001/M-53bcc7b6fb25c7fe6cd2.out |
| M-fb18e1c93ebda1b24cd8 | -0.312000 | 0.210650 | 14.2220 | jobs/M-fb18e1c93ebda1b24cd8/attempt_001/M-fb18e1c93ebda1b24cd8.out |
| M-865c2c963108f066ff0f | -0.297890 | 0.226100 | 14.2585 | jobs/M-865c2c963108f066ff0f/attempt_001/M-865c2c963108f066ff0f.out |
| M-1d6f476a695fd89535c3 | -0.302370 | 0.222980 | 14.2955 | jobs/M-1d6f476a695fd89535c3/attempt_001/M-1d6f476a695fd89535c3.out |
| M-17323aff94fd9368db5b | -0.295320 | 0.233170 | 14.3809 | jobs/M-17323aff94fd9368db5b/attempt_001/M-17323aff94fd9368db5b.out |

## 4. 结论

- 已使用本机真实 Gaussian 09W 跑通“声明式模板构建 → MMFF 构象/GJF → Gaussian 优化与轨道验收 → 主动学习四分支训练/选样/完成”的完整小规模流程，并生成 `labels.csv`、`report.md`、`round-comparison.json`、`branches/`。
- 这些数值来自 HF/STO-3G 测试协议，只能证明文件、执行、日志解析与筛选流程可用；不能用于论文结论或候选材料性能判断。真实任务请按用户指定或文献证据设置计算方法。
- 原始结果见 `e2e_g09_result.json`；复现脚本 `run_e2e_g09.py`。
