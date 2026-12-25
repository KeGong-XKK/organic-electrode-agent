# 架构设计与模块状态

状态：v0.4，核心引擎与声明式反应模板已实现并通过模拟器端到端测试；真实 Gaussian 环境需使用者配置后验证。模块位于 `src/organic_electrode/`；内置模板位于 `src/organic_electrode/template_data/`。

## 1. 产品行为

用户说“用 NTCDA 与芳香二胺设计低 gap 的有机电极候选”时，Agent 应完成：名称解析/结构检索、官能团筛选、位点枚举、有限模型构建、构象准备、Gaussian 输入生成、预算内提交、结果验收和报告。用户已配置的模型及计算协议可复用；名称歧义或连接规则缺失时只追问影响结构的关键问题。

构建器为通用声明式反应模板引擎：模板 JSON 声明两侧角色 `label`、位点 SMARTS/原子约束、偶联与封端原子操作以及元素计量变化；内置 5 个模板（旧二酐–二胺 `ab-nh-ch-capped-v1`，以及保留末端基团的二酸–二胺酰胺、二醛–二胺亚胺、二异氰酸酯–二醇聚氨酯、二酸–二醇聚酯）。用户/Agent 可通过 `template_files` 提供自定义模板（`oea template validate` 校验，不执行代码）。连接与封端来源优先级：用户指定 > 参考文献 > 联网搜索 > 唯一模板默认，记录在 `resolution.connection_source/evidence`。旧 A–B 模型二酐未连接侧为 N–H 酰亚胺端基，二胺未连接侧去除 NH2 并在相邻碳补 H。

规则解析支持 manual、auto、literature、hybrid。`auto`/`hybrid` 在当前唯一受支持模板内自动选择反应/封端模板并记录来源；用户显式覆盖优先。用户提供正文和 SI 后，`oea literature` 抽取页级文本与候选证据，由 Agent 复核后填入 `explicit_overrides`。详见 [解析规范](../skills/organic-electrode-design/references/resolution.md) 和 [可迁移性规范](portability.md)。

分子构建后默认进入主动学习：多样性初始集 → Gaussian 标签 → 模型训练 → 低 gap 选样 → Gaussian 验证 → 重训。用户未指定算法时使用 Ridge、Tanimoto KRR、Random Forest 和 Extra Trees 四分支；指定时只运行所选算法。详见 [主动学习规范](../skills/organic-electrode-design/references/active-learning.md)。

## 2. 层次与边界

```mermaid
flowchart TD
    U[用户：两类单体与筛选目标] --> A[Skill：理解需求与展开配置]
    A --> R0[规则解析：用户指定、模板、文献证据]
    R0 --> P[任务配置与预检]
    P --> D[数据库检索与来源记录]
    D --> V[结构标准化与官能团校验]
    V --> R[反应模板与有限模型构建]
    R --> G[构象生成与预优化]
    G --> Q[Gaussian 输入与任务管理]
    Q --> L[结果验收与标签]
    L --> O[排名和可追踪报告]
    L --> M[主动学习：默认四算法训练与低 gap 选样]
    M --> Q
```

Agent 负责理解、路由和解释；结构编辑、预算、提交去重和结果验收由确定性代码实现。数据库返回的文字是数据，不能改变运行配置或被执行为命令。

| 模块（实际文件） | 输入 → 输出 | 核心职责 |
| --- | --- | --- |
| `config.py` | 用户意图 + 环境配置 → 固化任务 | 版本/未知字段校验、规则解析与显式覆盖、模板 auto 推断、默认值展开与来源记录、算法/预算校验、Gaussian route 生成、环境校验 |
| `literature.py` | 正文 + SI → 方法证据 | PDF/TXT/MD 页级文本、正则候选字段、页码/摘录、冲突提示；不自动解析协议 |
| `discovery.py` | 名称/结构/类别/CID → 来源记录 | PubChem PUG REST（SMARTS 类别预筛，含模板自定义类别查询）、请求预算、重试退避、缓存、原始响应与请求索引、404 与网络失败区分、来源去重、O(N) 内存增量多样性选样与漏斗统计 |
| `templates.py` | 模板 JSON + 标准化单体 → 产物图与映射 | 模板 schema 校验、角色位点识别、偶联/封端原子操作、原子映射、元素守恒、去重、自动模板匹配、示例验证 |
| `chemistry.py` | 兼容接口 + 构象 | 将旧 `sites/construct/validate_monomer` 委托 `templates.py`（默认内置模板），保留 ETKDGv3+MMFF94s 构象与 scaffold |
| `gaussian_parser.py` | Gaussian 日志 → 验收标签/续算坐标 | route/终止/标题/电荷/原子/元素/几何/轨道严格验收、G16/G09 正常终止、步数超限坐标恢复、同几何判定 |
| `execution.py` | 输入 + 环境 → 作业状态 | local/SSH/already_on_server、direct/PBS/Slurm、doctor 预检、提交/取回/关闭状态、参数引用与注入防护 |
| `learning.py` | 合格标签 + 候选 → 预测与验证 | 完整产物 Morgan+8 描述符特征、四算法估计器、Tanimoto/RBF 混合核、最远点初始集/补样、按实际候选数自适应的初始/批量规模、骨架分组交叉验证、排序指标 |
| `workflow.py` | 全部阶段 → SQLite 状态与报告 | 运行锁、科学摘要（排除 execution）与授权转换、独立运行实例 ID、发现/构建/准备、去重提交与预算、submission_unknown 阻塞与 reconcile、attempt 续算、分支同步与终态失败/补样、失败策略成本报告、模板/连接来源 manifest |
| `cli.py` | 命令行 → JSON 输出 | `oea` 子命令与错误退出码 |
| `common.py` | 工具函数 | 原子写文件/JSON/CSV、sha256 摘要、跨平台运行锁 |

## 3. 结构检索

第一适配器为 PubChem PUG REST。名称解析和子结构/类别检索分开：固定 NTCDA 用名称解析并核对结构；“芳香二胺”展开为 `aromatic_primary_diamine` 类别查询（SMARTS `[NX3;H2]-c.[NX3;H2]-c`，PubChem 对不连通分量按 AND 处理），本地再用 `validate_monomer` 严格确认两个合适伯胺位点。其他类别：`primary_diamine`、`cyclic_dianhydride`。不假定远端接受任意 SMARTS；本仓库只内置已验证的三个类别查询。实测 PubChem 类别查询前 200 条中有效候选比例约 68%（芳香二胺）与 72%（环状二酐），仍需本地过滤与预算控制。

每次检索保存请求参数、请求时间、响应摘要和原始响应文件。候选保存数据库 ID、结构、来源 URL、首次出现时间和查询 ID；同结构来自多个来源时保留全部来源。固定请求预算、结果数量上限、重试次数和退避；遇到服务端截断或本地上限时报告 `truncated=true`。网络错误与合法零结果分别记录。缓存不得伪装成新检索。

数据库检索结果的有效候选多于用户指定构建数量时，不按 PubChem 返回顺序简单截取前 N 个：`select_diverse()` 先为每个不同的 Murcko 骨架选取代表分子（组内逐行相似度和求中位，超大组回退首个成员），再按 Morgan 指纹最大最小 Tanimoto 距离（增量最远点采样，内存 O(N)）补足剩余名额；选中的数量不足时仍报告 `truncated=true`，`discovery-report.json` 记录入选分子数、骨架数与每侧 `funnel` 漏斗（原始记录/拒绝/唯一有效/上限/入选/截断/请求上限/选择方式）。检索是带 MaxRecords 上限的候选快照，不能宣称覆盖全部 PubChem 合格单体。用户自己显式给出的 SMILES 清单则保持原顺序截取。

## 4. 状态与恢复

使用每次运行独立的 SQLite 数据库（`state.sqlite`，单行 JSON 状态，事务提交后显式关闭连接），通过跨平台协调锁 `.coordinator.lock` 串行化公共命令；高并发计算由调度器承担。任务科学摘要不含 `execution`；仅执行授权模式（prepare_only→execute）变化可在原目录重新 plan 并记录 `authorization_history`。每次新建运行生成独立 UUID `run_id`，远端目标目录已存在时拒绝覆盖。终态失败使初始集不足时自动最远点补样并记录 `baseline_history`。候选状态：`discovered → validated → constructed → geometry_ready → input_ready`，各阶段失败记录为 `rejected` 并附原因/证据，不静默跳过。

计算尝试状态：`planned → submitting → queued/running → finished → accepted/rejected`。提交超时或回执不明进入 `submission_unknown`，恢复时先核对调度器（`reconcile`），不直接重提。每次计算重试是新 attempt，引用原 attempt；输入、输出及终止原因只追加归档。步骤上限续算需验证末次坐标和元素顺序；SCF、几何不变和协议变化分别处理。默认每分子最多 2 次重试（可配置），重试也计入总作业预算。终态失败不阻塞分支推进，但保留在拒绝表与报告。

## 5. 去重与身份

- `structure_id`（当前单体 `S-<sha20>`）：标准化后保留指定立体信息的结构摘要。
- `candidate_id`（当前 `M-<sha20>`）：结构、模型模板/拓扑摘要；保留所有母体来源与反应路径。
- 构象元数据保存在 `geometry-report.json`（种子、构象搜索、能量、力场），当前每候选选一个低能力场构象。
- `protocol_id`：规范化计算设置的摘要（`digest(task["quantum"])`）。
- `job_key`/提交去重：当前按 `candidate_id` + 每 attempt 目录 + 协议摘要控制，同一候选不重复提交（除已验证失败续算）。

不要仅凭文件名或分子名称共享 DFT 结果。相同产物而不同来源可以共享结果；不同协议不可混合训练（任务摘要改变必须新建运行）。

## 6. Gaussian 与计算环境

主动学习 `initial_samples`/`batch_size` 默认 `auto` 策略：`prepare` 按实际 ready 候选数 N 计算（N=10 取 10；否则 `min(max(10, ceil(0.4N)), N-1)` 且不超过提交预算；批量 `max(1, min(10, ceil(0.1N)))`），写入 `screening-report.json`、state 与 `report.md`；`advance`/补样使用有效值。

主动学习默认 `failure_policy=global_shared_infeasible`：分支间共享去重 DFT 尝试与全局终态失败可行域，但成功标签训练集按分支本地归属；`round-comparison.json` 与 `report.md` 报告每分支逻辑查询数、失败归属、共享成功标签以及全局唯一尝试/失败/重试成本。

执行前使用者明确选择自己的电脑或服务器。服务器需指定 `ssh`、`already_on_server` 等连接方式，并独立指定调度器（`none`/`pbs`/`slurm`）。所有连接与资源配置和材料任务分离，详见 [计算环境规范](../skills/organic-electrode-design/references/compute-environment.md)。未配置环境、未设置 `execution.mode=execute` 或未带 `--execute` 时阻止提交。

执行器使用参数数组及受控模板，外部名称/SMILES 不拼入 shell 命令；SSH 主机名、调度器指令、路径均校验/引用。Gaussian stdin/stdout 与调度器作业号解析分开；包装器约定见计算环境规范。

Gaussian 验收检查：正常终止（G16/G09）、优化收敛、输入/输出原子与电荷自旋对应、计算协议一致、优化后几何与最终 SCF 对应、有限轨道值以及正 gap。首版仅支持受限闭壳层；开放壳层返回不支持，不把 alpha/beta 轨道混算。无频率验证的结果记录 `minimum_verified=false`，不能宣称无虚频的极小值。

## 7. 历史代码迁移

旧目录（`NTCDA-gap-four` 等历史实验）不随本包发布。已迁移对应能力：轨道解析与坐标检查、受控 Gaussian 输入与账本、有限重试/续算、四算法主动学习与分组验证、共享 DFT 去重。旧代码中的固定规模与 NTCDA 命名已去掉，方法不一致从警告改为标签隔离/拒绝。

## 8. 分阶段验收状态

| 阶段 | 可交付功能 | 当前状态 |
| --- | --- | --- |
| M1 化学闭环 | 明确 SMILES → 产物 → 三维 → GJF | 已实现/已测：多二酐、多二胺、对称/非对称、元素守恒/连接映射/无效位点拒绝/构象可复现 |
| M2 检索 | PubChem → 可追踪候选 | 已实现；模拟测试覆盖过滤/去重/截断/类别端点；真实小规模 PubChem 查询验证通过（名称、芳香二胺、环状二酐） |
| M3 计算 | local/PBS/Slurm → 验收与报告 | 解析/执行/预检/状态恢复已实现并有解析/脚本测试、模拟器闭环；真实 Gaussian 端到端未验收 |
| M4 筛选 | 多样性种子与默认四算法主动学习 | 已实现并有模拟器完整四分支循环、去重、终态失败与未知提交测试 |
| M5 发布 | 安装包、Skill、教程、测试 | 已补齐 README、SKILL、示例、LICENSE、CI；待用户初始化 Git 仓库并推送 GitHub |

首个真实演示应控制在少量单体和计算任务内；通过后再扩大到大规模候选池。规划中的网络请求和计算作业不在设计/测试阶段自动执行。
