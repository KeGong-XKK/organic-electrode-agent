# 可迁移性与单体扩展规范

状态：核心引擎已实现；下述验收矩阵按当前测试与实现状态标注。可迁移性通过实际测试与明确记录的范围约束保证，而不是承诺任意两种分子都能反应。

## 不依赖具体单体名称

核心层代码不包含 NTCDA、PMDA、某个分子数量、固定初始标签数或专属分类字段。名称只用于展示和检索；结构身份由规范化分子图及其摘要产生。

同一反应模板接受任意符合官能团与拓扑约束的单体，包括脂肪族、芳香族、杂芳族和非对称单体。具体结构仍须通过价态、位点、元素支持和构象检查。“芳香二胺”只是可选检索过滤条件，不是二胺模板的全局限制。

支持三种组合：固定 A 搜索 B、固定 B 搜索 A、同时搜索 A/B。两侧均可输入名称、SMILES、CID、类别查询或清单；清单按结构去重，`discover` 与 `build` 记录各侧预算与截断。

## 可扩展模块契约

| 接口（当前实现） | 责任 | 不应依赖 |
| --- | --- | --- |
| `discovery.PubChem` / `discover_component` | 名称解析、类别/子结构搜索、批量结构读取、来源保存 | 反应编辑、Gaussian |
| `templates.py`（声明式模板） | 模板 schema 校验、角色位点识别、偶联/封端操作、原子映射、元素守恒、模板匹配与示例验证 | 单体名称、服务器路径、任意代码执行 |
| `chemistry.construct` / `sites` | 兼容入口，委托通用模板引擎 | 单体名称、服务器路径 |
| `chemistry.geometry` | 构象与质量检查 | 任务 ID 格式、训练轮数 |
| `gaussian_parser.parse` | 日志验收、单位规范、续算坐标 | 单体属于哪个家族 |
| `execution.Executor` | 提交、状态、取消/核对、回执解析 | 分子化学规则 |
| `literature.read_references` | 原文页文本定位、证据提取、不确定项 | 擅自改变用户指定配置 |
| `config.resolve` / `load_environment` | 合并用户、文献、模板与环境设置 | 将实验合成方法混作量化方法 |

接口边界由模块文件划分；反应模板以声明式 JSON 定义（`template_id`、`model_id`、角色 `label`/位点 SMARTS/约束、偶联与封端操作、`formula_delta`、`validation_examples`），保存在 `src/organic_electrode/template_data/` 或由任务 `template_files` 提供。新增反应通常只需编写并校验模板 JSON（`oea template validate`），无需修改引擎代码；仅更换单体分子不需要修改模板。

已内置：`dianhydride-diamine-imidization-v1`（旧 `ab-nh-ch-capped-v1`）、`diacid-diamine-amide-v1`、`dialdehyde-diamine-imine-v1`、`diisocyanate-diol-urethane-v1`、`diacid-diol-ester-v1`。旧 `ab-nh-ch-capped-v1` 是二酐–二胺模型策略，不得迁移为所有反应的默认端基；新模板默认保留未反应端基。不支持的 `reaction_template`/`model.template` 或角色标签会明确拒绝；多候选模板自动匹配报歧义。

## 平台、环境与安装

- Python 3.10+；Windows、Linux、macOS 可做配置准备和结构处理；实际支持范围以依赖和 CI 验证结果为准。Gaussian 只在用户实际安装、许可与平台支持的环境运行。
- 使用 `pathlib` 与 UTF-8，路径允许中文和空格；项目内引用相对于任务文件解析；测试覆盖含空格运行目录（`run with spaces`）。
- 运行产物保存相对路径（`jobs` 内），机器路径只在独立环境配置中解析。
- 运行锁使用文件系统 `O_CREAT|O_EXCL`，核心层不导入 `fcntl`。
- 科学计算依赖（RDKit/NumPy/SciPy/scikit-learn/threadpoolctl）、PDF 依赖（pypdf）与调度器（OpenSSH/PBS/Slurm）分别配置；整理配置不要求本机 Gaussian。
- Skill 整个目录包含解释所需引用资料；执行引擎独立安装，不依赖 Skill 相对原实验目录的位置。
- 数据、权重、Gaussian 文件与论文全文不进入默认代码发行包（`.gitignore` 排除 `runs/`、`.chk`、`.fchk`、`.rwf` 等）；用户提供的论文保留在本地运行目录。
- 每次运行记录版本、模板、配置摘要和输入摘要（`manifest.json`）。

## 可迁移性验收矩阵（当前状态）

1. **含中文和空格的新路径引用可解析**：已测含空格运行路径；任务相对文献路径由 `literature` 解析；中文路径依赖 Python UTF-8/Path 读写（Windows 本机测试环境路径含中文）。
2. **固定 A/固定 B/双变量同一流水线**：已测 PMDA/NTCDA/BTDA × 多种二胺；示例覆盖固定二胺、固定二酐/类别检索与双变量清单。
3. **至少三种二酐与四类二胺骨架**：已测 PMDA、NTCDA、BTDA；二胺覆盖乙二胺类、苯二胺、杂芳二胺、非对称二胺。
4. **单胺/多胺/酰胺/盐/自由基/重叠位点明确拒绝**：已测；开链酸酐由环拓扑检查拒绝（未单独测试用例时由 `sites` 逻辑保证）。
5. **local/PBS/Slurm 仅换环境配置**：调度脚本与参数校验已测；本机执行适配已实现，真实集群待用户环境验证。
6. **多来源去重/协议隔离**：`discover_component` 保留多来源并去重已测；`protocol_id` 与任务摘要隔离（摘要含 `resolved_template`、排除 `execution`）已实现。
7. **通用反应模板**：5 个内置模板的示例构建、schema 反例、自定义模板文件、自动/显式匹配与连接来源优先级已测。
8. **长路径与运行实例隔离**：Windows 长路径原子写、独立 `run_id`、目标目录拒绝覆盖、SQLite 关闭已测。
7. **文献类型**：文本抽取流程已测（TXT 多文献冲突、缺失文件、DOI 未获取全文）；真实扫描 PDF/正文+SI 的 OCR/视觉复核需使用者验证。

以上为当前实现阶段的检查结果；真实 Gaussian 与真实集群/扫描版 PDF 的验收仍需在用户环境完成。
