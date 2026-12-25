# 项目文件地图

更新：2026-12-25。运行生成的 `runs/`、缓存目录（`__pycache__/`、`.pytest_cache/`）、Gaussian 临时文件（`*.chk`/`*.fchk`/`*.rwf`）由 `.gitignore` 排除，不随项目发布。

## 1. 顶层结构

```text
organic-electrode-agent/
├── README.md / README.en.md      # 中文/英文入口说明与快速开始
├── LICENSE                       # MIT
├── pyproject.toml                # 包元数据、依赖、oea 入口、模板 JSON package-data
├── .gitignore / .gitattributes
├── .github/workflows/tests.yml   # Ubuntu/Windows × Python 3.10/3.12 CI
├── configs/
│   └── environments/             # 本机 / SSH-Slurm / SSH-PBS / 服务器本地 Slurm 环境模板（configured=false）
├── docs/                         # 架构、使用、验收、审查、设计文档与文档索引（见下）
├── e2e/                          # 可发布的端到端测试流程（simulated / gaussian09w 两套，见 e2e/README.md）
├── examples/                     # 可直接运行或参考的任务 JSON 与示例文献文本
├── reports/                      # 验收记录与自动检查结果摘要
├── scripts/
│   └── validate_design.py        # 离线示例/环境/Markdown 链接检查
├── skills/organic-electrode-design/  # 复制到 Agent 技能目录的 Skill 与规范参考
├── src/organic_electrode/        # 引擎源码与内置声明式反应模板
└── tests/                        # pytest 自动化测试
```

## 2. 文档目录 `docs/`

| 文件 | 内容 |
| --- | --- |
| `README.md` | 文档导航与 Skill 参考索引 |
| `file-map.md` | 本文件：项目文件地图 |
| `architecture.md` | 模块职责、流程图、状态恢复、去重身份、Gaussian 验收与阶段状态 |
| `portability.md` | 可迁移性、模板扩展契约与验收矩阵 |
| `usage.md` / `usage.en.md` | 从安装到真实计算、文献解析、模板与主动学习的逐步指南 |
| `validation.md` | 自动化测试覆盖、模拟/真实边界与发布前人工验证建议 |
| `design/2026-12-25-review-fixes-and-generic-reaction-templates-design.md` | 审稿问题修复 + 通用反应模板设计规格 |
| `design/2026-12-25-review-fixes-and-generic-reaction-templates-plan.md` | 对应实施计划 |
| `reviews/SCI_REVIEW.md` | 2026-12-24 基线（提交 `2377097`）的工程与 SCI 研究审查报告 |

## 3. 源码 `src/organic_electrode/`

| 文件 | 责任 |
| --- | --- |
| `__init__.py` / `__main__.py` | 版本导出与 `python -m organic_electrode` 入口 |
| `cli.py` | `oea` 子命令：capabilities、plan/run、discover/build/prepare、submit/collect/advance/restart/reconcile/watch/report/resume、doctor、literature、templates、template validate |
| `config.py` | 任务 schema 0.2 校验、规则/文献/自动模板解析、连接来源优先级与证据校验、量子协议默认值、环境配置校验 |
| `templates.py` | 声明式反应模板 schema 校验、位点识别、原子操作执行、元素守恒、去重、自动模板匹配、示例验证 |
| `template_data/` | 5 个内置模板 JSON：二酐–二胺酰亚胺化、二酸–二胺酰胺、二醛–二胺亚胺、二异氰酸酯–二醇聚氨酯、二酸–二醇聚酯 |
| `chemistry.py` | 旧兼容接口（`construct`/`sites`/`validate_monomer` 委托通用引擎）、`molecule`/`canonical`/`atom_counts`/`scaffold`、ETKDGv3+MMFF94s 构象与图保持校验 |
| `discovery.py` | PubChem PUG REST 检索（名称/CID/类别 SMARTS/属性分批）、来源与请求索引、缓存、重试、O(N) 内存多样性选样与漏斗统计 |
| `gaussian_parser.py` | Gaussian 日志严格验收（route/终止/标题/电荷/原子/元素/几何/轨道）、HOMO–LUMO gap 提取、步数超限坐标恢复 |
| `execution.py` | local / SSH / already_on_server 与 direct / PBS / Slurm 适配；`doctor` 预检、`launch` 目录防覆盖、`retrieve` 区分传输异常与缺失、调度器状态查询 |
| `learning.py` | Morgan+8 描述符特征、Ridge/Tanimoto-KRR/RF/ExtraTrees、最远点初始集与补样、骨架分组 GroupKFold、排序指标 |
| `literature.py` | PDF/TXT/MD 逐页文本、方法证据正则（含括号记号与反应/端基线索）、冲突提示、未检出状态语义 |
| `workflow.py` | SQLite 状态、协调锁、科学任务摘要与执行授权转换、独立运行实例 ID、发现/构建/准备、提交账本与预算、续算、分支同步、初始集补样、失败策略成本报告、模板/连接来源 manifest |
| `common.py` | 原子写（含 Windows 长路径）、JSON/CSV、摘要、`run_lock` |

## 4. 内置反应模板 `src/organic_electrode/template_data/`

| 文件 | template_id / model_id | 角色 `a` / `b` | 建议 |
| --- | --- | --- | --- |
| `dianhydride-diamine-imidization-v1.json` | `dianhydride-diamine-imidization-v1` / `ab-nh-ch-capped-v1` | `dianhydride` / `diamine` | 旧默认模板，N–H/C–H 封端 |
| `diacid-diamine-amide-v1.json` | `diacid-diamine-amide-v1` / `ab-amide-open-v1` | `diacid` / `diamine` | 保留 COOH/NH2 端基 |
| `dialdehyde-diamine-imine-v1.json` | `dialdehyde-diamine-imine-v1` / `ab-imine-open-v1` | `dialdehyde` / `diamine` | 保留 CHO/NH2 端基 |
| `diisocyanate-diol-urethane-v1.json` | `diisocyanate-diol-urethane-v1` / `ab-urethane-open-v1` | `diisocyanate` / `diol` | 保留 NCO/OH 端基 |
| `diacid-diol-ester-v1.json` | `diacid-diol-ester-v1` / `ab-ester-open-v1` | `diacid` / `diol` | 保留 COOH/OH 端基 |

自定义模板放在任务目录（如 `templates/<id>.json`），任务中以 `template_files` 引用，先用 `oea template validate` 校验。规范见 [reaction-templates.md](../skills/organic-electrode-design/references/reaction-templates.md)。

## 5. Skill `skills/organic-electrode-design/`

| 路径 | 内容 |
| --- | --- |
| `SKILL.md` | Agent 操作规范：数量询问、连接/封端优先级（用户指定 > 参考文献 > 联网搜索 > 唯一模板默认）、模板编写/验证、执行安全与结果报告边界 |
| `agents/openai.yaml` | 兼容其他 Agent 平台的元数据 |
| `references/reaction-templates.md` | 声明式模板 schema、操作语义、5 个内置模板、LLM 编写/校验流程与范围限制 |
| `references/contracts.md` | 任务/环境/结果字段契约、CLI、运行目录与 manifest |
| `references/resolution.md` | 规则解析、文献证据、优先级与未检出语义 |
| `references/chemistry.md` | 通用建模规则、旧二酐–二胺模板细则与封端位置限制 |
| `references/active-learning.md` | 四算法、初始集补样、共享成本口径（`global_shared_infeasible`）、输出解释 |
| `references/compute-environment.md` | 计算位置/连接/调度器配置与安全边界 |

## 6. 示例 `examples/`

| 文件 | 内容 |
| --- | --- |
| `minimal-auto.json` | 最短输入（PMDA + 二胺清单），自动解析模板与协议默认值 |
| `ntcda-diamines.json` | NTCDA + PubChem 芳香二胺类别检索示例 |
| `fixed-diamine.json` | 固定二胺、检索二酐的示例 |
| `multiple-monomers.json` | 两侧多单体清单枚举示例 |
| `literature-example.json` | 引用 `references/sample-method.txt` 的文献抽取示例（合成演示文本） |
| `references/sample-method.txt` | 文献抽取示例输入 |
| `drafts/literature-driven.json` | 待文献确认的草稿（null 字段，不可直接提交） |

## 7. 测试 `tests/`

| 文件 | 覆盖范围 |
| --- | --- |
| `conftest.py` | 共享 fixture（NTCDA/PMDA/BTDA、任务、缩减树规模） |
| `test_templates.py` | 声明式模板 schema/操作/位点/计量正反例、5 个内置模板、自动匹配与歧义、模板校验报告 |
| `test_chemistry.py` | 旧二酐–二胺接口回归（NTCDA-001 精确图、多单体元素守恒、无效胺拒绝、构象） |
| `test_config.py` | 模板解析与角色校验、自定义 `template_files`、连接来源优先级与证据、算法/预算/失败策略、环境校验 |
| `test_discovery.py` | PubChem 模拟检索、来源/去重/截断、SMARTS 类别查询、漏斗统计、大规模增量多样性选样 |
| `test_literature.py` | 页级文本、证据/冲突、括号记号（`6-31G(d,p)`、`D3(BJ)`）、未检出状态 |
| `test_parser.py` | Gaussian 日志验收/拒绝与步数超限恢复 |
| `test_execution.py` | PBS/Slurm 脚本与注入拒绝、SSH 目标校验、传输异常 vs 缺失、目录防覆盖 |
| `test_pipeline.py` | 模拟器四分支主动学习闭环与 resume、未知提交、授权转换、初始集补样、成本报告、合并重复产物、酰胺模板准备 |
| `test_utils.py` | Windows 长路径原子写、SQLite 连接关闭 |
| `test_cli.py` | `capabilities`、`templates`、`template validate`、最小任务 `plan` |

## 8. 报告与端到端测试目录 `e2e/`

- `reports/READINESS.md`：当前验收状态与范围限制。
- `reports/design-check-results.json`：自动检查摘要（测试数、示例校验、模拟与真实 Gaussian 端到端）。
- `e2e/README.md`：两套端到端流程的说明、运行命令与主动学习证据索引。
- `e2e/simulated/`：小规模端到端模拟验证（`task.json`、`env.json`、`run_e2e.py`、`run/`、`e2e_result.json`、`e2e_report.md`）。使用明确标注的模拟执行器；结果不代表真实 DFT 或材料性能。
- `e2e/gaussian09w/`：小规模真实 Gaussian 09W 端到端测试（`task.json`、`env.json`、`run_e2e_g09.py`、`run/`、`e2e_g09_result.json`、`e2e_g09_report.md`）。使用 `F:/G09W/g09.exe`（`input_mode=file_args`）；测试任务显式指定简单 `HF/STO-3G` + `loose` + `CalcFC` 以验证流程，正式任务的方法/基组/溶剂必须由用户或文献指定。
- 两套目录均包含 `run/branches/<algorithm>/{round_001,final}/`、`run/round-comparison.json`、`run/report.md` 中的主动学习记录；运行产生的 `g09_work/`、`g09_scratch/`、`simulated_work/`、`simulated_scratch/` 被 `.gitignore` 排除。
