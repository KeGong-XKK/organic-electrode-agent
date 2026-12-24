# Organic Electrode Agent

**简体中文** | [English](README.en.md)

GitHub 仓库：<https://github.com/KeGong-XKK/organic-electrode-agent>

用二酐（A）与二胺（B）两类反应单体设计有机电极候选分子：自动检索/校验单体、枚举 A–B 连接与封端、构建有限分子模型和三维构象、调用 Gaussian 计算 HOMO–LUMO gap，并用主动学习筛选低 gap 分子。

项目同时提供：

- 可独立使用的 Python 引擎与 `oea` 命令行（`src/organic_electrode/`）。
- 供 AI Agent 使用的 Skill：`skills/organic-electrode-design/`。
- 任务/环境示例、离线设计检查脚本与测试。

> **当前能力边界（如实说明）**：化学构建、PubChem 检索、Gaussian 输入/日志解析、本机/SSH/PBS/Slurm 执行适配和四算法主动学习均已实现，并有模拟器端到端测试（49 项通过）。仓库内**尚未**在真实 Gaussian 16/09 安装上完成端到端实算验收；真实计算前请先用你的环境运行 `oea doctor` 并做小样本验证。文献读取提供页级文本与证据抽取，最终协议判断由 Agent/使用者复核确认，不声称自动精确复现论文。

## 核心功能

| 需求 | 实现 |
| --- | --- |
| 指定两类单体，自动联网找候选 | `oea discover` 调用 PubChem PUG REST：支持名称、SMILES、CID、类别查询（芳香伯二胺、伯二胺、环状二酐）。类别查询使用 SMARTS 预筛并在本地用严格官能团规则二次校验；保存原始响应、来源 URL、请求参数、缓存和截断标记 |
| 自动构建分子 | `oea build` 枚举两个酸酐位点 × 两个伯胺位点，未反应侧按 `ab-nh-ch-capped-v1` 封端（二酐侧 N–H 酰亚胺，二胺侧 C–H），做元素守恒、单连通、电荷/自由基、连接映射和去重 |
| 三维构象与 Gaussian 输入 | `oea prepare` 使用 ETKDGv3 多构象 + MMFF94s 预优化选择最低能力场构象，生成 `.mol` 与 `.gjf` |
| 手动或自动决定连接/封端 | `resolution.mode` 支持 `manual` / `auto` / `literature` / `hybrid`；显式 `model.template` 优先；`auto`/`hybrid` 在当前唯一受支持模板范围内自动选择并记录来源；其他模板会明确拒绝 |
| 参考文献判断方法 | `oea literature` 抽取 PDF/TXT/MD 的页级文本，输出 `method-evidence.json`（泛函、基组、色散、溶剂、优化/频率、电荷多重度、软件版本等候选值及页码/摘录/冲突）；Agent 复核后填入任务的 `explicit_overrides` |
| 指定 Gaussian 计算方式 | 环境配置独立于材料任务：本机 `local`；服务器 `ssh` 或 `already_on_server`；调度 `none` / `pbs` / `slurm`。`oea doctor` 预检程序、目录、调度命令 |
| 主动学习筛选低 gap | 多样性初始集 → Gaussian 标签 → 默认四算法（Ridge、Tanimoto KRR、Random Forest、Extra Trees）独立训练/选样/共享 DFT → 分组交叉验证 → 排名报告。用户显式指定算法时只运行所选分支 |
| 可恢复与可审计 | SQLite 状态、运行锁、每次提交预算、未知提交 `submission_unknown` 需先核对、步数超限可恢复几何重试、拒绝原因记录、预测/实测分列 |

有限模型轨道 gap **不能**直接等同于聚合物带隙、电导率或电极性能；未做频率计算时 `minimum_verified=false`。

## 安装

需要 Python 3.10+。主要依赖：RDKit、NumPy、SciPy、scikit-learn、threadpoolctl、pypdf。

```bash
# 在仓库根目录
python -m pip install -e .
# 或安装为普通包
python -m pip install .

# 运行测试（需要 pytest）
python -m pip install -e ".[test]"
pytest -q
```

Gaussian 需由使用者自行安装并配置；仓库不包含 Gaussian。PubChem 名称/类别检索需要网络，结构构建与模拟测试可离线运行。

## 快速开始（只准备，不提交计算）

```bash
oea capabilities
oea plan examples/minimal-auto.json --output runs/demo
oea discover --run runs/demo
oea build --run runs/demo
oea prepare --run runs/demo
oea report --run runs/demo
```

或一步完成准备阶段：

```bash
oea run examples/minimal-auto.json --output runs/demo
```

`examples/minimal-auto.json` 只显式给出两类单体（PMDA 与乙二胺/对苯二胺清单），其余规则由 `auto` 模式解析：反应模板和封端模板自动选择 `dianhydride-diamine-imidization-v1` / `ab-nh-ch-capped-v1`，计算协议补全默认值并在 `resolution-report.json` 记录来源。

其他示例：

- `examples/ntcda-diamines.json`：NTCDA + PubChem 芳香伯二胺类别检索。
- `examples/fixed-diamine.json`：固定对苯二胺，检索环状二酐。
- `examples/multiple-monomers.json`：多种二酐 × 多种二胺。
- `examples/drafts/literature-driven.json`：等待文献阅读后填写协议字段的草稿。
- `configs/environments/`：本机、SSH+PBS、SSH+Slurm、已登录 Slurm 四种待填环境模板。

离线检查示例与文档链接：

```bash
python scripts/validate_design.py
```

## 使用真实参考文件

1. 在任务 JSON 的 `references` 中放入本地相对路径（正文/SI）或 DOI/URL。示例：

```json
"references": [
  {"id": "paper-1", "kind": "file", "path": "references/paper.pdf", "role": "main_text"},
  {"id": "si-1", "kind": "file", "path": "references/si.pdf", "role": "supporting_information", "parent_id": "paper-1"}
]
```

2. 抽取页级文本与证据：

```bash
oea literature path/to/task.json --output runs/demo-literature
```

3. Agent 或使用者阅读 `runs/demo-literature/` 下各页文本和 `method-evidence.json`，确认哪些参数来自论文、哪些未报告或冲突，然后在任务 JSON 中填写 `resolution.mode`（`literature` 或 `hybrid`）与 `resolution.explicit_overrides`，再 `oea plan ...`。抽取结果是“需要上下文复核”的候选值，不会自动覆盖任务。

## Gaussian 计算环境

复制一份模板并填写为 `configured: true`：

```bash
cp configs/environments/local-computer.json my-local-env.json
# 编辑 my-local-env.json：gaussian.executable 或 wrapper 二选一、work_dir、scratch_dir、cores、memory_gb
oea doctor --environment my-local-env.json
```

- 本机（`target=local_computer`）：`connection.method=local`，`scheduler.kind=none`，直接执行 Gaussian。
- 服务器 SSH（`remote_server` + `connection.method=ssh`）：使用现有 SSH config 别名或 host/user，`authentication` 仅 `ssh_config` 或 `agent`，必须 `host_key_policy=strict`；不要写入密码/私钥内容。文件通过 SSH 标准输入/输出传输。
- 已在服务器上（`connection.method=already_on_server`）：引擎直接在当前机器运行，不再建立 SSH。
- 调度器独立选择：`none`（直接运行）、`pbs`（qsub/qstat）、`slurm`（sbatch/squeue）。PBS 可用 `queue/account/walltime`；Slurm 可用 `partition/account/walltime`。
- `gaussian.wrapper` 约定为接收 `.gjf` 标准输入、输出 Gaussian 日志到标准输出的包装程序（若需 `g16.sh <id>` 风格包装器，请在包装器内部完成参数适配）。

真实计算前把任务 JSON 的 `execution.mode` 从 `prepare_only` 改为 `execute`（这是显式授权开关，二者缺一不可）：

```bash
oea run path/to/task.json --output runs/demo --environment my-local-env.json --execute
# 主动学习多轮循环（每轮重新提交/收集/选样直到 complete 或超时）
oea watch --run runs/demo --environment my-local-env.json --execute --poll-seconds 300 --max-hours 72
```

也可以分步执行：`oea submit --run ... --environment ... --execute`、`oea collect --run ...`、`oea advance --run ...`、`oea restart --run ... --execute`、`oea reconcile --run ... --id ... --scheduler-id ...`、`oea report --run ...`。

## 主动学习筛选

任务默认 `screening.mode=active_learning`。省略 `screening.algorithms` 时运行四种算法：`ridge`、`tanimoto_krr`、`random_forest`、`extra_trees`；显式给出非空列表时只运行所选算法。

- 无历史标签时，从可用候选按完整分子图指纹最远点采样得到共同初始集。
- 各分支训练集 = 共同初始标签 + 本分支此前选中的已验收标签；选样只看本分支训练数据，共享已完成的同协议 DFT 结果。
- 交叉验证按单体骨架分组，至少 10 个有效标签且至少 2 个分组才训练；不满足时明确报错而非伪造分数。
- 预算按去重后的提交尝试计数（含重试）；`submission_unknown` 必须先核对调度器；终态失败不会阻塞后续轮次，并记录在拒绝表/报告中。
- 输出：`labels.csv`、`report.md`、`round-comparison.json`、`branches/<算法>/round_xxx/{metrics,predictions,batch,training-labels}.json`。

## 运行目录（典型）

```text
run/
  request.json / resolved-task.json / resolution-report.json / manifest.json
  state.sqlite
  monomers.json / discovery-report.json / discovery-rejections.json
  candidates.json / build-report.json / build-rejections.json
  structures/*.mol / inputs/*.gjf
  geometry-report.json / initial-selection.json
  jobs/<candidate_id>/attempt_001/<id>.gjf|.out
  branches/<algorithm>/round_001/{metrics,predictions,batch,training-labels}.json
  branches/<algorithm>/final/...
  labels.csv / round-comparison.json / report.md
  environment.json
```

## 作为 Agent / Skill 使用

1. 安装引擎并确认 `oea` 在 PATH 中（`oea capabilities` 可列出算法、传输、调度器能力）。
2. 将 `skills/organic-electrode-design/` 整个目录放入你的 Agent 技能目录（例如 Claude Code 的个人技能目录 `~/.claude/skills/organic-electrode-design/`，或项目内 `.claude/skills/`；Codex 等支持同格式 Skill 的平台按其约定放置）。也可在 Claude Code 中直接打开本仓库并引用该 `SKILL.md`。
3. 用自然语言给出两类单体和目标，例如：

   > 用 NTCDA 与芳香二胺设计低 HOMO–LUMO gap 的有机电极候选；先用我的电脑计算（环境配置在 `my-local-env.json`），预算 50 次提交。

Skill 会引导 Agent：先确认单体角色、封端/连接规则（手动或自动）、参考文献、计算环境，然后生成/检查任务 JSON，调用 `oea` 执行检索、构建、准备、计算与主动学习，并解释报告。具体操作规范见 [SKILL.md](skills/organic-electrode-design/SKILL.md)。

## 文档导航

- [架构与模块状态](docs/architecture.md)
- [可迁移性与扩展规范](docs/portability.md)
- [设计文件检查说明](docs/validation.md)
- [任务与结果契约](skills/organic-electrode-design/references/contracts.md)
- [二酐–二胺化学与建模规范](skills/organic-electrode-design/references/chemistry.md)
- [手动/自动/文献规则解析](skills/organic-electrode-design/references/resolution.md)
- [主动学习规范](skills/organic-electrode-design/references/active-learning.md)
- [计算环境与连接规范](skills/organic-electrode-design/references/compute-environment.md)
- [可用性验收记录](reports/READINESS.md)

## 已知限制

- 仅支持中性闭壳层单重态、单段几何优化（不支持频率/Link1/开放壳层）。
- 当前只有一个已验证反应/封端模板 `ab-nh-ch-capped-v1`；新连接或端基需独立定义、验证后再加入。
- 产物为虚拟枚举结构（`feasibility_status=virtual_unverified`），生成结构不代表已合成或已实验验证。
- 文献抽取基于文本正则与页码证据，扫描 PDF 或结构图需 OCR/视觉复核；缺失字段保持未解决。
- 真实 Gaussian 16/09 的端到端实算未包含在自动化测试中；`oea doctor` 只能确认配置与命令可访问，不能替代小规模试算。
- PubChem 服务可用性、限速与查询结果数量由外部决定；达到上限会标记 `truncated=true`。

## 许可证

[MIT](LICENSE)
