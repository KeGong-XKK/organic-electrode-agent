# 端到端测试流程（E2E）

本目录保存两套小规模端到端流程验证，可随项目发布到 GitHub；目录内只保留脚本、任务/环境配置、报告与必要日志，Gaussian 临时 scratch/rwf/chk 不纳入版本控制。

| 目录 | Gaussian 执行 | 用途 | 报告 |
| --- | --- | --- | --- |
| `simulated/` | `SIMULATED_GAUSSIAN` 模拟执行器 | 快速验证声明式模板构建 → 模拟 Gaussian 日志验收 → 四分支主动学习完整闭环（含执行授权转换、每次运行独立 run_id） | `simulated/e2e_report.md` |
| `gaussian09w/` | 本机真实 `F:/G09W/g09.exe`（Gaussian 09W RevC.01，Windows `input_mode=file_args`） | 小规模真实计算验证构建 → Gaussian 优化/轨道验收 → 重试续算 → 四分支主动学习 | `gaussian09w/e2e_g09_report.md` |

## 重要说明

- **测试专用简化方法**：`gaussian09w` 的 `task.json` 显式指定 `HF/STO-3G`、`dispersion=null`、`solvation=null`、`Opt=(MaxCycles=30,Loose,CalcFC)`、`%nprocshared=4`，只为加快连通性验证。**引擎默认方法没有改成 HF/STO-3G**；正式任务的计算方法、基组、色散、溶剂与收敛标准必须来自用户指定或经过核实页码的参考文献（写入 `quantum` 或 `resolution.explicit_overrides`）。HF/STO-3G 的 gap 数值不可用于材料筛选结论或论文。
- `gaussian09w` 中 `%nprocshared=4` 表示单个 Gaussian 作业使用 4 个共享内存核，作业按 `max_concurrent_jobs=1` 顺序提交。实测 Gaussian 09W 同时启动多个独立 `g09.exe` 进程会出现 `Thread and Process ID are zero in wsystem` 错误，因此本地 09W 建议顺序提交。
- Windows Gaussian 09W 环境配置要点见 `skills/organic-electrode-design/references/compute-environment.md`：
  - `gaussian.input_mode: "file_args"`（`g09.exe input.gjf output.out`）
  - `gaussian.executable_dir: "F:/G09W"`（设置 `GAUSS_EXEDIR`）
- `simulated/` 使用树模型测试默认参数（完整 384 棵树），结果只用于流程验证。

## 主动学习过程如何体现

两套流程都实际执行了“共同初始集 → 四分支训练/分组交叉验证 → 预测并选样 → 新标签计算 → 最终重训”的过程，证据包括：

- `run/initial-selection.json`：farthest-first 多样性初始集（两套均为 10 个候选；`screening.initial_samples`/`batch_size` 设为 `auto`，由 `prepare` 按实际 ready 候选数计算并写入 `run/screening-report.json`）。
- `run/branches/<algorithm>/round_001/`：
  - `batch.json`：本轮选中的候选与预测 gap；
  - `predictions.json`：对未选候选的预测排名；
  - `metrics.json`：骨架分组交叉验证 MAE/RMSE/R² 与训练标签 ID；
  - `training-labels.json`：本分支当轮使用的标签。
- `run/branches/<algorithm>/final/`：加入新验收标签后的最终重训与指标。
- `run/round-comparison.json`：每算法每轮选择数、选中 ID/预测值、验收数、MAE、最低实测 gap，以及 `failure_policy`、全局去重尝试成本与每分支逻辑查询/共享标签成本。
- `run/report.md`：包含 `## Active learning rounds` 表、`## Branch cost accounting` 表、拒绝尝试与科学限制说明。
- `e2e_report.md` / `e2e_g09_report.md`：新增 `## 主动学习过程` 表格汇总四分支选样与训练变化。

两套测试的主动学习结果摘要：

- **simulated**：12 候选，初始 10；四分支第 1 轮均选中剩余 2 个候选（`M-e9f6ce18402dde6d3f65`、`M-c8713221ed48f10cfcba`），最终训练标签 12 个，`complete`。
- **gaussian09w**：11 候选，初始 10；四分支第 1 轮均选中剩余候选 `M-fb18e1c93ebda1b24cd8`（预测 gap：`ridge 13.978`、`tanimoto_krr 9.432`、`random_forest 13.891`、`extra_trees 14.268 eV`），真实 HF/STO-3G 验收 gap 为 `14.222 eV`；最终训练标签 11 个，`complete`。其中 `M-51b90b9d201a017df13d` 首次 `opt_step_limit`，通过 `restart` 续算 `attempt_002` 成功。

## 复现

在仓库根目录安装依赖后：

```bash
# 模拟流程（无需 Gaussian）
python e2e/simulated/run_e2e.py

# 真实 Gaussian 09W 流程（需要本机 F:/G09W/g09.exe；约 15 分钟）
python e2e/gaussian09w/run_e2e_g09.py
```

脚本会自动重写本目录的 `task.json`、`env.json`、`run/`、结果 JSON 与报告；运行产生的 `g09_work/`、`g09_scratch/`、`simulated_work/`、`simulated_scratch/` 为临时目录，已在 `.gitignore` 中排除。
