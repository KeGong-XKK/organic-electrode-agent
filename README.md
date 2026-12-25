# Organic Electrode Agent

**简体中文** | [English](README.en.md)

GitHub 仓库：<https://github.com/KeGong-XKK/organic-electrode-agent>

输入两类反应单体（内置模板：二酐+二胺、二酸+二胺、二醛+二胺、二异氰酸酯+二醇、二酸+二醇；其他单体类别可由 Agent 按声明式模板 JSON 编写并校验），连接/封端方式按 **用户指定 > 参考文献 > 联网搜索 > 唯一模板默认** 确定，工具会自动完成：

1. 去 PubChem 联网搜索符合条件的候选分子（也可以直接给 SMILES 或名称）；当符合条件的分子多于要构建的数量时，会按不同骨架类型和结构指纹多样性挑选，尽量覆盖不同类型；
2. 按声明式反应模板构建 A–B 有限分子模型、生成三维构象和 Gaussian 输入文件；
3. 调用 Gaussian 计算 HOMO–LUMO gap，并用主动学习筛选低 gap 候选（默认 Ridge、Tanimoto-KRR、Random Forest、Extra Trees 四种算法）。

> 说明：产物是虚拟计算模型；有限模型的轨道 gap 不能直接当作真实聚合物带隙或电极性能。真实 Gaussian 计算前，请先在自己电脑或服务器上做小样本试算。

## 方式一：AI Agent 模式

**第 1 步：安装工具**

```bash
git clone git@github.com:KeGong-XKK/organic-electrode-agent.git
cd organic-electrode-agent
python -m pip install -e .
```

**第 2 步：把 Skill 放到 Agent 的技能目录**

把整个 `skills/organic-electrode-design/` 文件夹复制到你的 Agent 技能目录，例如 Claude Code：

```text
~/.claude/skills/organic-electrode-design/
```

**第 3 步：直接用一句话告诉 Agent**

> 用 NTCDA 和芳香二胺设计低 HOMO–LUMO gap 的有机电极候选。先用 PubChem 搜索，构建 50 个候选分子；计算用我电脑上的 Gaussian（环境配置在 `my-local-env.json`），最多 50 次提交。

**要构建多少个候选分子必须由你明确指定**。Agent会读取 `SKILL.md`，并在执行任何命令前先确认：①两类单体是什么、哪种与哪种聚合、各自固定/清单/检索；②连接与封端方式是否由你指定，否则是否有参考文献，再否则联网检索并编写/选择声明式模板；③构建多少个候选分子（主动学习初始/批量规模未指定时按实际候选数自动调整）；④计算方法（泛函/基组/色散/溶剂/收敛）是否指定或来自文献；执行 Gaussian 前还要确认本机或服务器环境。然后生成任务文件并调用 `oea` 完成后续步骤。

## 方式二：自己运行命令

### 第 1 步：安装并检查

```bash
python -m pip install -e .
oea capabilities
```

### 第 2 步：先跑一个不需要 Gaussian 的演示

```bash
oea run examples/minimal-auto.json --output runs/demo
```

这条命令会完成“检索/读取单体 → 构建分子 → 生成构象和 Gaussian 输入”，不会提交计算。结果在 `runs/demo/`：

- `candidates.json`：生成的候选分子
- `geometry-report.json`：三维构象是否成功
- `inputs/*.gjf`：Gaussian 输入预览
- `report.md`：阶段汇总
- `resolution-report.json`：哪些设置是自动推断、哪些是模板默认值

`examples/minimal-auto.json` 里只写了 PMDA 和 12 个二胺；封端方式、计算协议等会按 `auto` 模式自动选择并记录来源（示例中的“构建 20 个候选”只是演示设置）。**你自己的任务要明确指定构建多少个分子**：改 `budget.max_candidates`（去重后候选分子总数），并把 `components.a.max_candidates` / `components.b.max_candidates` 设得足够大，然后看 `build-report.json` 的 `candidate_count` 是否达到目标。要换成自己的单体，复制这个文件，只改 `components.a` 和 `components.b` 即可：

```json
"components": {
  "a": {"role": "dianhydride", "input": {"mode": "smiles", "value": "你的二酐 SMILES"}, "max_candidates": 1},
  "b": {"role": "diamine", "input": {"mode": "list", "items": [
    {"mode": "smiles", "value": "二胺1 SMILES"},
    {"mode": "name", "value": "二胺2 的 PubChem 名称"}
  ]}, "max_candidates": 10}
}
```

如果只固定一种二酐、想自动搜二胺，把 `b.input` 改成：

```json
{"mode": "class", "value": "aromatic_primary_diamine"}
```

### 第 3 步：配置 Gaussian 并真正计算

1. 复制一份环境模板，例如本机：

   ```bash
   cp configs/environments/local-computer.json my-local-env.json
   ```

2. 打开 `my-local-env.json`，填写并保存：
   - `configured`: 改成 `true`
   - `gaussian.executable`: Gaussian 可执行文件路径（或改用 `gaussian.wrapper`）
   - `work_dir`、`scratch_dir`: 可写目录
   - `resources.cores`、`resources.memory_gb`: 核数和内存

3. 检查配置：

   ```bash
   oea doctor --environment my-local-env.json
   ```

4. 复制一份任务文件，把 `"execution": {"mode": "prepare_only", ...}` 改成 `"mode": "execute"`。

5. 运行计算（本地直接运行，或服务器 SSH/PBS/Slurm 都可以）：

   ```bash
   oea run 你的任务.json --output runs/demo --environment my-local-env.json --execute
   oea watch --run runs/demo --environment my-local-env.json --execute --poll-seconds 300 --max-hours 72
   ```

`watch` 会反复“提交/收集 / 主动学习选下一批”，直到筛选完成或超时。最终看 `runs/demo/report.md` 和 `runs/demo/labels.csv`。

如果你要连服务器：复制 `configs/environments/ssh-slurm-server.json` 或 `ssh-pbs-server.json`，填好 SSH config 别名（或 host/user）和调度器字段；服务器连接方式与调度器（`pbs`/`slurm`）分开填写。不要填写密码或私钥内容。

## 参考文献怎么用（可选）

如果你有论文或补充材料，可以让 Agent 读，也可以自己运行。

**方式 A：让 Agent 读文献并确定方法**

把论文文件放到任务目录（例如 `references/paper.pdf`、`references/si.pdf`），然后对 Agent 说：

> 我有参考文献：正文 `references/paper.pdf`，补充材料 `references/si.pdf`。请先读取论文确定计算方法和模型，再按论文设置用 NTCDA 和芳香二胺构建 50 个候选分子并计算。

Agent 会调用 `oea literature` 抽取逐页文本和候选参数，阅读页码/摘录后，把确认的方法、基组、色散、溶剂等写入任务 JSON 的 `resolution.explicit_overrides`，并说明每条设置的依据；未写明的字段会保持未解决或明确标注为模板默认值。

**方式 B：自己运行**

1. 把论文放到任务所在目录，在任务 JSON 的 `references` 中写相对路径：

```json
"references": [
  {"id": "paper-1", "kind": "file", "path": "references/paper.pdf", "role": "main_text"},
  {"id": "si-1", "kind": "file", "path": "references/si.pdf", "role": "supporting_information", "parent_id": "paper-1"}
]
```

2. 运行抽取命令：

```bash
oea literature 你的任务.json --output runs/demo-literature
```

3. 看 `runs/demo-literature/` 下的逐页 `.txt` 和 `method-evidence.json`（页码、图表号、摘录、候选方法/基组/溶剂、冲突项），把确认的设置写入任务 JSON 的 `resolution.explicit_overrides`，再正常运行前面的流程。

如果用户没有指定连接/封端方式：提供了参考文献时 Agent 先运行 `oea literature`、阅读页码/摘录并据文献确定连接与封端（在 `resolution.connection_source` / `resolution.evidence` 记录依据）；没有参考文献时 Agent 联网检索相关计算建模惯例并记录来源证据；只有都无法确定时才回退到角色唯一匹配的内置模板并明确告知。

仓库自带一个可直接试的文献示例（示例文本为合成的演示文本，不是真实论文）：

```bash
oea literature examples/literature-example.json --output runs/lit-demo
```

详细步骤见 [docs/usage.md](docs/usage.md)。

## 常用命令速查

| 命令 | 作用 |
| --- | --- |
| `oea capabilities` | 查看支持的算法、内置模板、连接方式和调度器 |
| `oea templates` | 列出内置反应模板 |
| `oea template validate templates/custom.json` | 校验自定义声明式模板并运行验证示例 |
| `oea run task.json --output runs/demo` | 准备阶段（不提交计算） |
| `oea doctor --environment env.json` | 检查 Gaussian 环境配置 |
| `oea run task.json --output runs/demo --environment env.json --execute` | 执行一轮计算 |
| `oea watch --run runs/demo --environment env.json --execute` | 持续执行主动学习直到完成 |
| `oea report --run runs/demo` | 重新生成报告 |
| `oea literature task.json --output runs/lit` | 抽取参考文献方法和证据 |
| `python scripts/validate_design.py` | 离线检查示例和环境文件 |

其他步骤命令：`oea plan`、`oea discover`、`oea build`、`oea prepare`、`oea submit`、`oea collect`、`oea advance`、`oea restart`、`oea reconcile`。

## 重要说明

- 要构建的候选分子数由用户明确指定（`budget.max_candidates`），程序不会自行猜测；“构建分子数”和“Gaussian 提交次数预算”是两回事，后者由 `budget.max_job_submissions` 控制。
- 主动学习初始规模与每轮批量可省略/写 `"auto"`：引擎在构建并生成几何后按实际可用候选数 N 自动调整（N=10 取 10，否则 `min(max(10, ceil(0.4N)), N-1)`，批量 `max(1, min(10, ceil(0.1N)))`），结果写入 `screening-report.json` 与 `report.md`；如果实际候选数 <10 会明确报错。
- 正式任务的计算方法必须由用户指定或来自核实文献；测试用简化协议（如 HF/STO-3G + Loose + CalcFC）只用于流程验证，不能作为科学结论。
- PubChem 数据库检索结果多于构建数量时，会按不同骨架类型（Murcko 骨架）+ Morgan 指纹多样性挑选，而不是简单取前几个；用户自己列出的 SMILES 清单保持原顺序。
- 内置 5 个声明式模板：`dianhydride-diamine-imidization-v1`（旧 `ab-nh-ch-capped-v1`，二酐侧 N–H、二胺侧 C–H）、`diacid-diamine-amide-v1`、`dialdehyde-diamine-imine-v1`、`diisocyanate-diol-urethane-v1`、`diacid-diol-ester-v1`；新模板默认保留未反应端基。自定义模板通过任务 `template_files` 引用，由 `oea template validate` 校验，引擎只执行声明式 JSON，不执行生成代码。
- 旧 N–H/C–H 封端会删除二胺第二个氨基并补 H，因此邻/间/对苯二胺得到同一产物；样本数按唯一计算结构统计（见 `build-report.json` 的 `merged_duplicate_products`）。
- 默认四算法；用户指定算法列表时只运行指定算法。至少 10 个有效标签且至少 2 个骨架分组才会训练。
- 仅支持中性闭壳层单重态和单段几何优化；未做频率计算时 `minimum_verified=false`。
- 真实 Gaussian 16/09 端到端实算未在仓库自动化测试中验证；请先用小预算试算。Windows Gaussian 09W/16W 本地执行需在环境配置中设置 `gaussian.input_mode: "file_args"`（`g09.exe input.gjf output.out`）与 `gaussian.executable_dir`（或由可执行文件绝对路径推导 `GAUSS_EXEDIR`）。
- 文献正则提取只是线索，需要 Agent/人结合原文页码复核；未检出状态为 `not_detected_in_extracted_text`（`absence_verified=false`），不等于论文未报告。
- 四分支主动学习在 `failure_policy=global_shared_infeasible` 下共享去重 DFT 尝试与全局终态失败集合；`round-comparison.json` / `report.md` 报告分支逻辑查询与全局实际成本。
- PubChem 检索是有界的候选快照（`MaxRecords`/`max_requests`），报告 `funnel` 漏斗统计，不代表覆盖 PubChem 全部单体。
- 初始集因终态失败不足时会自动补样；`execution.mode` 从 `prepare_only` 改为 `execute` 可在原运行目录重新 `plan`/`run`，其他配置变更需新目录。

## 完整文档

- [文档导航](docs/README.md) / [项目文件地图](docs/file-map.md) / [端到端测试流程](e2e/README.md)
- [详细使用指南（中文）](docs/usage.md) / [Detailed Usage Guide (English)](docs/usage.en.md)
- [Agent Skill 说明](skills/organic-electrode-design/SKILL.md)
- [规则解析与参考文献](skills/organic-electrode-design/references/resolution.md)
- [二酐–二胺化学与建模规范](skills/organic-electrode-design/references/chemistry.md)
- [任务配置字段说明](skills/organic-electrode-design/references/contracts.md)
- [计算环境与连接方式](skills/organic-electrode-design/references/compute-environment.md)
- [主动学习规则](skills/organic-electrode-design/references/active-learning.md)
- [声明式反应模板与连接/封端解析](skills/organic-electrode-design/references/reaction-templates.md)
- [测试说明](docs/validation.md) / [可用性验收记录](reports/READINESS.md) / [审稿报告](docs/reviews/SCI_REVIEW.md)

## 许可证

[MIT](LICENSE)
