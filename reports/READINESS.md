# 可用性与发布验收

更新：2026-12-25（在 2026-12-24 验收基础上完成审稿修复、通用声明式反应模板改造，以及本机真实 Gaussian 09W 小规模流程验证）

结论：**引擎、CLI、Skill、5 个内置声明式模板及对应测试已实现并通过本地自动化测试与离线示例检查；小规模端到端流程已分别用模拟执行器和本机真实 Gaussian 09W（`F:/G09W/g09.exe`）跑通。** 真实 Gaussian 测试使用显式测试专用简化协议（HF/STO-3G + Loose + CalcFC），只证明构建/执行/日志验收/主动学习流程连通；正式科学任务必须按用户指定或文献核实的方法计算，真实集群/扫描版 PDF 仍需在使用者实际环境验证。本轮未运行远端 GitHub Actions，也未创建 git commit。

## 实测结果（2026-12-25）

| 检查 | 结果 | 证据/范围 |
| --- | --- | --- |
| 自动化测试 | 82/82 通过 | `python -m pytest -q`（默认 Windows 临时目录，含长路径写入、Windows Gaussian `file_args`、自适应主动学习规模与可选收敛/初猜 Hessian 选项测试）；覆盖模板、化学、日志解析、配置、检索、文献、执行、主动学习、CLI |
| 离线示例检查 | 通过 | `python scripts/validate_design.py`：10 份示例/环境文件，0 错误；含 Markdown 本地链接检查 |
| 声明式反应模板 | 通过 | `tests/test_templates.py`：5 个内置模板示例构建、schema/操作/位点/计量反例、自动匹配与歧义、`oea template validate` |
| 使用前预检与自适应主动学习 | 通过 | `SKILL.md` 强制预检（单体类别/配对、连接与封端来源、候选数量与提交预算、计算方法、执行环境）；`initial_samples`/`batch_size` 默认 auto，按实际 ready 候选数 N 在 `prepare` 重算并写入 `screening-report.json`/`report.md`；显式值保持 explicit；82 项测试通过 |
| 审稿问题修复 | 通过 | B 独立 run_id/目录防覆盖；C `failure_policy=global_shared_infeasible` 与成本报告；D `6-31G(d,p)`/`D3(BJ)` 提取与 `not_detected_in_extracted_text`；E 同目录 execution.mode 授权转换；F 长路径/SQLite 关闭/SSH 语义/初始集补样；G 增量多样性选样与漏斗统计 |
| 模拟器端到端主动学习 | 通过 | `tests/test_pipeline.py`：四分支共享 DFT、去重、resume、`submission_unknown`、`prepare_only`、终态失败、初始集补样、成本报告、合并重复产物、酰胺模板准备 |
| 小规模端到端模拟流程 | 通过（模拟） | 项目内 `e2e/simulated/`：对苯二甲酸 + 12 个二胺（酰胺模板）→ 12 候选 / 12 模拟标签 / 12 次去重尝试 → 四分支主动学习 `complete`；详见该目录 `e2e_report.md` |
| 小规模真实 Gaussian 09W 流程 | 通过（测试专用简单协议） | 项目内 `e2e/gaussian09w/`：`F:/G09W/g09.exe`（G09RevC.01，Windows `input_mode=file_args`，`%nprocshared=4`）；草酸 + 11 个小分子二胺（酰胺模板）→ 11 候选 / 11 真实验收标签 / 12 次尝试（1 次 `opt_step_limit` 重试续算成功）→ 四分支主动学习 `complete`，耗时约 15 分钟；协议显式设为 `HF/STO-3G` + `Loose` + `CalcFC` 仅为快速连通性测试，未改引擎默认值；详见该目录 `e2e_g09_report.md` |
| Gaussian 日志验收 | 通过（合成日志） | 正常终止 G16/G09、route/标题/电荷/原子/元素/几何/轨道、截断、步数超限恢复（`tests/test_parser.py`） |
| 文献解析 | 已测文本抽取 | `tests/test_literature.py`：页级文本、候选值/冲突、缺失文件、DOI 未取得全文；真实扫描 PDF/SI 需人工/视觉复核 |
| 真实 Gaussian 计算 | 已通过流程验证（测试协议） | 使用 `F:/G09W/g09.exe` 完成上述小规模真实计算与日志验收；正式科学任务仍需按用户/文献指定协议做真实试算并核对结果 |
| PubChem 真实网络查询 | 本轮未重跑 | 相关逻辑有模拟测试；真实检索结果依赖网络与 PubChem 快照 |
| 从源码安装 / 打包 | 本轮未重跑 | `pyproject.toml` 已增加 `template_data/*.json` package-data；发布前应在干净环境执行 `pip install .` 并确认模板文件可读 |
| GitHub Actions CI | 本轮未重跑 | 现有 `.github/workflows/tests.yml` 配置未改；需推送后确认 4 个矩阵任务 |
| Git 仓库状态 | 本地工作区修改 | 本轮改动未提交；文档已整理为 `docs/README.md`、`docs/file-map.md`、`docs/design/`、`docs/reviews/` |

自动检查摘要见 [design-check-results.json](design-check-results.json)。

## 发布前仍需使用者完成的人工步骤

1. 在干净环境执行 `python -m pip install -e .`、`oea capabilities`（应列出 5 个内置模板）并确认 `oea template validate` 可用。
2. 用 `examples/minimal-auto.json` 跑 `oea plan/discover/build/prepare`，检查模板、拒绝记录、漏斗统计与 `resolution-report.json`。
3. 填写自己的本机或服务器环境文件，`oea doctor --environment ...` 通过后，把任务 `execution.mode` 改为 `execute`，在预算内做小规模真实 Gaussian 试算；可参考 `e2e/gaussian09w/task.json` 与 `env.json` 的结构。
4. 用真实 Gaussian 日志确认 `labels.csv`、`report.md`、`round-comparison.json` 与 `minimum_verified=false`，并核对真实计算成本口径。
5. 用真实论文 PDF/正文+SI 跑 `oea literature`，确认页级文本可读，Agent/使用者按页码填写 `explicit_overrides`、`template_files`（如需）与 `resolution.connection_source/evidence`。
6. 如需新单体类别/连接方式：按 `skills/organic-electrode-design/references/reaction-templates.md` 编写模板 JSON，先用 `oea template validate` 验证准备阶段，再报告假设与证据给用户确认。

## 当前范围限制

- 仅中性闭壳层单重态、单段几何优化；不支持频率/Link1、开放壳层、TD-DFT 或周期模型。
- 内置 5 个反应模板；旧 `ab-nh-ch-capped-v1` 的 C–H 封端会消除二胺第二个连接位置信息（邻/间/对苯二胺同产物）；新模板保留未反应端基但仍属有限计算模型。
- 模板固定两个角色槽位 `a`/`b`、每个产物一对单体的单次连接；不支持三个以上单体类型、多聚链、多位点同时成键或多步串联反应；模板只解释声明式 JSON，不执行代码。
- 主动学习为贪心最低预测 gap 选样，不是不确定性驱动；树间方差不算已校准置信区间；`failure_policy=global_shared_infeasible` 表示分支共享去重 DFT 尝试与全局终态失败集合。
- 有限模型轨道 gap 不代表聚合物带隙或电极性能；产物为虚拟枚举结构，未验证可合成性。
- `e2e/simulated/` 的端到端结果全部来自模拟执行器（gap 由候选 ID 摘要生成），不代表真实 DFT 结果；`e2e/gaussian09w/` 的 HF/STO-3G 结果仅验证真实 Gaussian 09W 执行与流程，不能作为材料筛选或论文科学结论。
- Windows Gaussian 09W 本地执行需 `gaussian.input_mode="file_args"` 与 `GAUSS_EXEDIR`（`gaussian.executable_dir` 或由可执行文件绝对路径推导）；引擎默认仍为 `stdin` 模式。
