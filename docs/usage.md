# 详细使用指南（中文）

[简体中文](usage.md) | [English](usage.en.md)

本指南给出从安装到真实 Gaussian 计算、文献解析和主动学习的完整步骤。想快速试用请先看根目录 [README](../README.md)。

## 1. 流程总览

```text
你的输入：两类单体（名称 / SMILES / CID / 类别查询 / 清单；内置二酐+二胺、二酸+二胺、二醛+二胺、二异氰酸酯+二醇、二酸+二醇，或自定义模板）
   ↓ oea discover   PubChem 自动联网检索 + 按选定模板位点校验
   ↓ oea build      按声明式反应模板枚举位点，生成 A–B 有限模型（记录原子映射与封端）
   ↓ oea prepare    ETKDG 构象 + MMFF 预优化 + 生成 Gaussian .gjf
   ↓ oea submit/collect/watch  调用 Gaussian 并验收日志，得到 HOMO–LUMO gap
   ↓ 主动学习        默认 Ridge / Tanimoto-KRR / Random Forest / Extra Trees 四分支筛选低 gap
输出：labels.csv、report.md、round-comparison.json、branches/ 下每轮预测与指标
```

内置 5 个声明式模板（旧 `ab-nh-ch-capped-v1` 酰亚胺化模板，以及酰胺、亚胺、聚氨酯、聚酯开链端基模板）；任务可通过 `template_files` 引用经 `oea template validate` 校验的自定义模板。仅支持中性闭壳层单重态和单段几何优化。

## 2. 安装

要求 Python 3.10+：

```bash
git clone git@github.com:KeGong-XKK/organic-electrode-agent.git
cd organic-electrode-agent
python -m pip install -e .
oea capabilities          # 查看已实现的后端和算法
python -m pip install -e ".[test]" && pytest -q   # 可选：跑测试
```

不需要 Gaussian 就可以完成检索、构建和准备阶段；运行真实计算前需要你自己安装 Gaussian 并填写环境配置。

## 3. 任务 JSON 怎么写

最简方式是在示例基础上修改。`examples/minimal-auto.json` 只显式给了两类单体，其余全部自动解析。你可以复制它，只改 `components.a` 和 `components.b`：

```json
{
  "schema_version": "0.2",
  "name": "我的筛选任务",
  "reaction_template": null,
  "components": {
    "a": {
      "role": "dianhydride",
      "input": {"mode": "smiles", "value": "O=C1OC(=O)c2cc3C(=O)OC(=O)c3cc12"},
      "max_candidates": 1
    },
    "b": {
      "role": "diamine",
      "input": {"mode": "list", "items": [{"mode": "smiles", "value": "NCCN"}]},
      "max_candidates": 10
    }
  },
  "model": null,
  "quantum": null,
  "budget": {"max_candidates": 20, "max_job_submissions": 20, "max_concurrent_jobs": 2, "max_retries_per_molecule": 2},
  "screening": {"mode": "active_learning", "objective": "minimize_gap", "initial_samples": 10, "batch_size": 2, "max_rounds": 2, "acquisition": "lowest_predicted_gap", "branch_policy": "independent_shared_dft"},
  "execution": {"mode": "prepare_only", "environment": null},
  "task_kind": "design_request",
  "resolution": {"mode": "auto", "allow_template_defaults": true, "explicit_overrides": {}, "on_ambiguity": "record_alternatives_and_ask"},
  "references": []
}
```

说明：

- **必须由用户明确指定要构建多少个分子**：`budget.max_candidates` 是构建并去重后的候选分子总数，程序没有隐式默认值；上面 JSON 中的 `20` 只是示例。`components.a.max_candidates` / `components.b.max_candidates` 是每侧检索/校验上限，需要设得足够大才能生成目标数量（固定一侧时可设为 1）；构建后检查 `build-report.json` 的 `candidate_count` 和 `truncated`，如果实际数量不足要如实报告原因。若 Agent 对话中没有给出数量，必须先询问用户，不能直接套用示例值。
- `budget.max_candidates`（构建多少分子）与 `budget.max_job_submissions`（允许提交多少次 Gaussian，含重试）是两回事，都要明确；“计算 N 个分子”有歧义时要先澄清指哪个。
- 组分输入 `mode`：`smiles`、`name`（PubChem 名称解析）、`cid`（PubChem CID）、`class`（`aromatic_primary_diamine` / `primary_diamine` / `cyclic_dianhydride`），或 `list` 组合多个条目。
- `reaction_template`：内置模板 ID 或 `template_files` 中的自定义模板 ID；`resolution.mode`：`manual` / `auto` / `literature` / `hybrid`。`auto`/`hybrid` 按角色标签（及显式 SMILES 消歧）选择唯一匹配模板并记录来源；显式 `reaction_template`、`template_files`、`model.template` 或 `explicit_overrides` 优先。
- `quantum` 可选 `optimization_convergence`（`default`/`loose`/`tight`）与 `optimization_hessian`（`default`/`initial`→`CalcFC`）；快速流程测试可用简单协议（如 HF/STO-3G + loose + initial），正式任务必须使用用户指定或文献核实的计算方法。
- **连接/封端解析优先级**：用户指定 > 参考文献 > 联网搜索 > 唯一模板默认。在 `resolution` 中用 `connection_source`（`user_specified`/`references`/`web_search`/`template_default`）与 `evidence`（`user`/`literature`/`web` 条目）记录依据；`references` 需非空参考文献与 literature 证据，`web_search` 需含 url 或 query 的 web 证据。
- `template_files`：可选，自定义模板 JSON 路径列表（相对任务文件）；先运行 `oea template validate path/to/template.json`。详见 [reaction-templates.md](../skills/organic-electrode-design/references/reaction-templates.md)。
- 省略 `screening.algorithms` 时默认四算法；显式非空列表只运行所选算法。
- 主动学习规模：`screening.initial_samples` 与 `batch_size` 可省略或写 `"auto"`（默认 auto）：解析阶段先按 `budget.max_candidates` 暂定，`prepare` 在构建后按实际 ready 候选数 N 重算（N=10 取 10；否则 `min(max(10, ceil(0.4N)), N-1)`，受提交预算封顶；批量 `max(1, min(10, ceil(0.1N)))`），写入 `screening-report.json` 与 `report.md`；显式数字保持用户指定。
- 只有 `execution.mode=execute` **且**命令行带 `--execute` 才会提交 Gaussian。
- 预算：`max_candidates` 目标构建候选数，`max_job_submissions` 总提交次数（含重试），`max_concurrent_jobs` 并发数，`max_retries_per_molecule` 每分子重试上限。`initial_samples` 至少 10，且不能超过构建数和提交预算；如果用户要求的构建数小于 10，要说明无法训练主动学习。

完整字段契约见 [contracts.md](../skills/organic-electrode-design/references/contracts.md)，其他示例在 `examples/`。

## 4. 准备阶段命令

```bash
oea capabilities
oea plan examples/minimal-auto.json --output runs/demo
oea discover --run runs/demo
oea build --run runs/demo
oea prepare --run runs/demo
oea report --run runs/demo
```

或者一步完成准备阶段：

```bash
oea run examples/minimal-auto.json --output runs/demo
```

检查结果：

- `runs/demo/resolution-report.json`：字段来源、`connection_source`、`evidence`、所选模板 ID/来源/摘要。
- `runs/demo/discovery-report.json` / `discovery-rejections.json`：检索数量、截断标记、`funnel` 漏斗统计、被拒绝结构；PubChem 是有界候选快照，不代表覆盖全部单体；`diversity` 字段记录每侧入选分子数和覆盖的骨架数。PubChem 数据库结果超过候选上限时，会先覆盖不同 Murcko 骨架，再按 Morgan 指纹最大最小 Tanimoto 距离（最远点采样）补足，不会只取 PubChem 前几个结果；用户自己提供的 SMILES 清单保持原顺序。
- `runs/demo/build-report.json` / `build-rejections.json`：模板 ID、候选数、分组、失败原因、漏斗与 `merged_duplicate_products`（不同母体对合并到同一唯一结构的计数）。
- `runs/demo/geometry-report.json`：构象生成成功/失败。
- `runs/demo/initial-selection.json`：多样性初始集；`screening-report.json`：有效 `initial_samples`/`batch_size`/`max_rounds` 与 auto/explicit 策略。

脚本离线检查示例和文档链接：

```bash
python scripts/validate_design.py
```

## 5. 使用参考文献确定计算方法

如果使用 Agent，直接把论文文件放到任务目录并对 Agent 说：

> 我有参考文献：正文 `references/paper.pdf`，补充材料 `references/si.pdf`。请先读取论文确定计算方法和模型，再结合我要构建的 50 个候选分子用 Gaussian 计算。

Agent 会执行下面的抽取步骤，阅读页码/摘录后把确认的设置写入 `explicit_overrides` 并说明依据。也可以自己按下面步骤运行。

仓库自带一个可直接运行的演示（`examples/literature-example.json` 引用 `examples/references/sample-method.txt`，示例文本是合成的演示文本，不是真实论文）：

```bash
oea literature examples/literature-example.json --output runs/lit-demo
```

自己使用真实论文时：

1. 在任务 JSON 的 `references` 中放入本地相对路径（正文/SI）或 DOI/URL：

```json
"references": [
  {"id": "paper-1", "kind": "file", "path": "references/paper.pdf", "role": "main_text"},
  {"id": "si-1", "kind": "file", "path": "references/si.pdf", "role": "supporting_information", "parent_id": "paper-1"}
]
```

2. 抽取页级文本与候选证据：

```bash
oea literature path/to/task.json --output runs/demo-literature
```

3. 阅读 `runs/demo-literature/` 下各页 `.txt` 和 `method-evidence.json`。每条证据含字段、候选值、页码、附近图表号、摘录、`requires_context_review` 状态；冲突字段会列在 `potential_conflicts`；未在抽取文本中检出的字段为 `not_detected_in_extracted_text`（`absence_verified=false`，不等于论文未报告）。

4. 确认后，在任务 JSON 中填写 `resolution.mode`（`literature` 或 `hybrid`）与 `resolution.explicit_overrides`，例如：

```json
"resolution": {
  "mode": "hybrid",
  "allow_template_defaults": true,
  "explicit_overrides": {
    "quantum.method": "B3LYP",
    "quantum.basis": "Def2SVP",
    "quantum.dispersion": "GD3BJ",
    "quantum.solvation": {"model": "SMD", "solvent": "Water"}
  },
  "on_ambiguity": "record_alternatives_and_ask"
}
```

注意：正则是线索而不是结论；论文中光学带隙、TD-DFT 激发能、两阶段优化+单点、周期性模型或开放壳层协议不能直接当作当前引擎的单段优化协议。缺失字段保持未解决；用模板补齐时应称为“基于文献并补全参数的方案”，不是严格复现。详见 [resolution.md](../skills/organic-electrode-design/references/resolution.md)。

## 6. Gaussian 计算环境

复制一份模板并填写为 `configured: true`：

```bash
cp configs/environments/local-computer.json my-local-env.json
```

最少需要填写：

- `gaussian.executable` **或** `gaussian.wrapper`（二选一）：Gaussian 可执行程序，或接收 `.gjf` 标准输入、把日志输出到标准输出的包装程序。
- `work_dir`、`scratch_dir`：可写目录。
- `resources.cores`、`resources.memory_gb`：每个作业的核数与内存。
- `configured: true`。

然后预检：

```bash
oea doctor --environment my-local-env.json
```

四种位置/连接：

| 场景 | `target` | `connection.method` | `scheduler.kind` |
| --- | --- | --- | --- |
| 自己的电脑 | `local_computer` | `local` | `none` |
| SSH 服务器 + PBS | `remote_server` | `ssh` | `pbs` |
| SSH 服务器 + Slurm | `remote_server` | `ssh` | `slurm` |
| 已在服务器上运行 | `remote_server` | `already_on_server` | `none` / `pbs` / `slurm` |

SSH 服务器还需要填 `host_alias`（或 `host`+`user`）、`authentication`（仅 `ssh_config` 或 `agent`）、`host_key_policy: "strict"`。**不要写密码或私钥内容。** 调度器字段：PBS 可用 `queue/account/walltime`；Slurm 可用 `partition/account/walltime`。文件通过 SSH 标准输入/输出传输。详见 [compute-environment.md](../skills/organic-electrode-design/references/compute-environment.md)。

模板位于 `configs/environments/`：`local-computer.json`、`ssh-pbs-server.json`、`ssh-slurm-server.json`、`onsite-slurm-server.json`。

## 7. 执行计算与主动学习

把任务 JSON 的 `execution.mode` 从 `prepare_only` 改为 `execute`，在同一运行目录重新执行 `oea plan` 或直接运行（manifest 会记录 `authorization_history`；只改 execution 不要求新目录）：

```bash
oea run path/to/task.json --output runs/demo --environment my-local-env.json --execute
# 主动学习多轮循环：反复提交/收集/选样，直到 complete 或超时
oea watch --run runs/demo --environment my-local-env.json --execute --poll-seconds 300 --max-hours 72
```

也可以分步控制：

```bash
oea submit  --run runs/demo --environment my-local-env.json --execute
oea collect --run runs/demo
oea advance --run runs/demo
oea restart --run runs/demo --execute
oea reconcile --run runs/demo --id <candidate_id> --scheduler-id <jobid>
oea report  --run runs/demo
```

主动学习规则：

- 省略 `screening.algorithms` 时默认四算法：`ridge`、`tanimoto_krr`、`random_forest`、`extra_trees`；显式非空列表只运行所选算法。
- 无历史标签时按完整分子图指纹最远点采样得到共同初始集；至少 10 个有效标签且至少 2 个骨架分组才训练。
- 各分支独立选样，训练集只含共同初始标签 + 本分支已选已验收标签；同协议 DFT 结果共享去重。
- 预算按去重后的提交尝试计数（含重试）；提交结果未知（`submission_unknown`）必须先核对调度器；终态失败不阻塞后续轮次并在报告中列出。
- `screening.failure_policy=global_shared_infeasible`：分支共享去重 DFT 尝试与全局终态失败集合；`round-comparison.json` 与 `report.md` 同时给出每分支逻辑查询数、失败归属、共享标签和全局唯一尝试/重试/失败成本。
- 若终态失败使共同初始集少于 `initial_samples`，`advance` 自动从未选中且 ready 的候选确定性补样（记录在 `baseline_history`）。
- 步数超限（`opt_step_limit`）且有重试额度时，`restart` 使用最后已验证坐标继续计算；重复旧几何会被拒绝。

详见 [active-learning.md](../skills/organic-electrode-design/references/active-learning.md)。

## 8. 运行目录输出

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

`report.md` 包含已验收 DFT gap 排名、失败策略/成本摘要、分支成本表与拒绝尝试；`round-comparison.json` 为对象（`failure_policy`、`rounds`、`global_cost`、`branch_cost`）；`labels.csv` 只含已验收标签。预测与实测始终分开保存。

## 9. 作为 Agent / Skill 使用

1. 安装引擎并确认 `oea` 在 PATH 中。
2. 复制 `skills/organic-electrode-design/` 整个目录到你的 Agent 技能目录（Claude Code 例如 `~/.claude/skills/organic-electrode-design/` 或项目内 `.claude/skills/`；其他支持的平台按其约定放置）。
3. 用自然语言告诉 Agent 单体和目标，必须包含**要构建多少个候选分子**，例如：

> 用 NTCDA 与芳香二胺设计低 HOMO–LUMO gap 的有机电极候选；用 PubChem 搜索并构建 50 个候选分子；先用我的电脑计算（环境配置在 `my-local-env.json`），最多 50 次提交。

如果对话中没有说明数量，Agent 会先问你“要构建多少个候选分子”（写入 `budget.max_candidates`），不会擅自沿用示例里的 20/50。执行前 Agent 还会依次确认：两类单体及聚合配对、连接/封端方式来源（用户指定 > 参考文献 > 联网搜索与模板校验 > 唯一模板默认）、候选数量与主动学习规模（未指定时 auto 按实际候选数调整）、计算方法是否指定或来自文献；提交 Gaussian 前再确认本机/服务器环境。之后才生成/检查任务 JSON 并调用 `oea` 完成检索、构建、准备、计算与主动学习，并解释报告。完整操作规范见 [SKILL.md](../skills/organic-electrode-design/SKILL.md)。

## 10. 科学限制与常见问题

- 有限模型轨道 gap 不等于聚合物带隙、电导率或电极性能；产物为虚拟枚举结构（`virtual_unverified`），生成结构不代表已合成。
- 未做频率计算时 `minimum_verified=false`，不能宣称无虚频极小值。
- 内置模板包括旧 `ab-nh-ch-capped-v1` 与 4 个保留端基的新模板；旧模板的 C–H 封端会消除二胺第二个连接位置的信息（邻/间/对苯二胺同产物）。任何新模板或封端策略都需要独立验证。
- 真实 Gaussian 16/09 端到端实算不在自动化测试中；`oea doctor` 只检查配置和命令可访问，不替代小样本试算。
- PubChem 名称/类别检索需要网络；达到上限会记录 `truncated=true`；网络失败记录为失败而非合法空结果；检索是有界快照，不能宣称覆盖全部合格单体。
- 文献提取基于文本正则，扫描 PDF 或结构图需 OCR/视觉复核；未检出 ≠ 未报告。
- 模拟执行器/模拟测试只验证流程，不等于真实 Gaussian、SSH 或调度器端到端验证。

更多文档：[文档导航](README.md)、[项目文件地图](file-map.md)、[架构与模块状态](architecture.md)、[可迁移性](portability.md)、[测试说明](validation.md)、[声明式反应模板](../skills/organic-electrode-design/references/reaction-templates.md)、[可用性验收记录](../reports/READINESS.md)。
