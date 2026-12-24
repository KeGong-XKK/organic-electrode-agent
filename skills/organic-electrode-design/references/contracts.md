# 任务与结果契约 v0.2

状态：任务解析、运行状态、CLI 与报告输出已实现。`scripts/validate_design.py` 仍是离线设计示例检查器；完整校验由 `oea plan` / `organic_electrode.config.resolve` 与 `load_environment` 执行。

## 输入

任务使用 JSON，`schema_version` 为 `0.2`。引擎对未知顶层字段拒绝并报告名称，避免拼写错误静默回退。用户输入可很短，Agent 将模板和环境默认值展开为完整配置后保存；原始输入另存为 `request.json`。

区分 `task_kind=design_request` 和 `task_kind=unresolved_draft`。草稿允许待推断字段为 null；设计请求在 `oea plan` 生成 `resolved-task.json` 后才可执行。`reaction_template`、`model`、`quantum` 的来源由 `resolution` 声明，不能把草稿直接传给提交器。

| 字段 | 含义与约束 |
| --- | --- |
| `name` | 任务展示名，不直接用作 shell 参数或路径 |
| `reaction_template` | 当前仅 `dianhydride-diamine-imidization-v1`；`auto`/`hybrid` 且为 null 时会推断该值 |
| `components.a/b.role` | 分别为 `dianhydride` / `diamine` |
| `components.a/b.input` | `name`、`smiles`、`cid`、`class` 配非空 `value`，或 `list` 配 `items`（每项为 name/smiles/cid/class）；类别查询支持 `aromatic_primary_diamine`、`primary_diamine`、`cyclic_dianhydride` |
| `components.a/b.max_candidates` | 每侧通过过滤后的候选上限，正整数；应配合用户要求的构建分子数设置，不能只填示例值 |
| `discovery` | 省略时补默认：`provider=pubchem`、`max_requests=100`、`max_retries=3`、`use_cache=true`；记录截断与失败。PubChem 结果超过候选上限时按 Murcko 骨架覆盖 + Morgan 指纹最大最小 Tanimoto 距离选多样性子集（`discovery-report.json` 记录 `diversity` 骨架数）；用户显式 SMILES 清单保持原顺序 |
| `model` | 当前仅 `ab-nh-ch-capped-v1`：A–B，二酐侧 N–H、二胺侧 C–H；字段 `template`、`stereochemistry`（仅 `preserve_and_flag_unspecified`）、`max_products_per_pair`（默认 32）、`num_conformers`（默认 10）、`seed`（默认 12020）。`auto`/`hybrid` 时 template 可自动推断；其余字段缺失需显式给出或 `allow_template_defaults=true` |
| `quantum` | `method`（默认 B3LYP）、`basis`（Def2SVP）、`dispersion`（GD3BJ/None）、`solvation`（`{"model": "SMD"\|"PCM", "solvent": "..."}` 或 null）、`charge`、`multiplicity`、`optimization_max_cycles`、`frequency`。首版仅接受 `charge=0, multiplicity=1, frequency=false`；缺失字段需显式给出或允许模板默认值 |
| `budget` | `max_candidates`：用户要求构建的去重后候选分子总数，**必须由用户明确指定，无隐式默认值**；`max_job_submissions`、`max_concurrent_jobs`（正整数）；`max_retries_per_molecule`（非负整数）。重试计入总预算；并发不得超过总提交预算。若用户只说了“计算 N 个分子”，Agent 必须澄清这是构建数还是 Gaussian 提交数 |
| `screening` | 默认 `mode=active_learning`；`algorithms` 省略时为四算法 `ridge/tanimoto_krr/random_forest/extra_trees`，显式非空列表替代默认，空/重复/未知拒绝；`initial_samples`（默认 120 且 >=10）、`batch_size`（20）、`max_rounds`（20）；`objective=minimize_gap`、`acquisition=lowest_predicted_gap`、`branch_policy=independent_shared_dft`；初始样本数不得超过候选数和提交预算 |
| `execution` | `prepare_only` 或 `execute`（默认 `prepare_only`）；`environment` 可引用环境文件路径或 null。只有 `mode=execute` 且 CLI 带 `--execute` 才提交 |
| `resolution` | `mode`：`manual/auto/literature/hybrid`；`allow_template_defaults`：bool；`explicit_overrides`：字段路径到值的映射（例如 `model.template`、`quantum.method`、`quantum.solvation.solvent`）；`on_ambiguity`：`record_alternatives_and_ask` |
| `references` | 文献列表：`id`、`kind`（`file`/`doi`/`url`）、`role`（`main_text`/`supporting_information`）、`file` 的 `path` 为相对任务路径；可选 `parent_id`；重复 ID 拒绝 |
| `task_kind` | `design_request` 或 `unresolved_draft`（引擎解析时统一写入为 `design_request`） |

`resolution.explicit_overrides` 在解析时最先应用；覆盖必须经过同样的参数与化学校验。`quantum.solvation` 为部分字典时，缺失的 `model`/`solvent` 会在允许模板默认值时补齐并记录来源；显式 `null` 表示无溶剂。字段路径只允许 `model`、`quantum`、`reaction_template` 开头。

示例中的 B3LYP/Def2SVP、GD3BJ 和 SMD（水）用于与原实验方案衔接，是显式示例/模板默认值，不表示对所有电极材料都最合适。

## CLI（`oea`）

```text
oea capabilities
oea plan task.json --output runs/example
oea discover --run runs/example
oea build --run runs/example
oea prepare --run runs/example
oea advance --run runs/example
oea submit --run runs/example --environment env.json --execute
oea collect --run runs/example
oea restart --run runs/example --execute
oea reconcile --run runs/example --id <candidate_id> --scheduler-id <jobid>
oea report --run runs/example
oea resume --run runs/example [--environment env.json] [--execute]
oea watch --run runs/example --environment env.json --execute [--poll-seconds 300] [--max-hours 72]
oea run task.json --output runs/example [--environment env.json] [--execute]
oea doctor --environment env.json
oea literature task.json --output runs/example-literature
```

`plan` 只验证并展开配置，不访问网络或提交任务。`discover` 对 `name`/`cid`/`class` 输入访问 PubChem 并缓存原始响应，对 `smiles` 直接记录用户输入；结果写 `monomers.json`。`build` 生成 `candidates.json`。`prepare` 生成构象、`.gjf`、初始集。`run` 无 `--execute` 时只执行准备阶段；带 `--execute` 时按 `cycle()` 提交/收集/推进一轮（本地 direct 执行会在 `submit` 内同步完成）。`watch` 重复循环直到 `complete` 或超时。已有输出目录会核对任务摘要；配置改变必须创建新运行。

## 运行目录与数据（实际输出）

```text
run/
  request.json
  resolved-task.json
  resolution-report.json   # field_defaults、explicit_overrides、literature_review 状态
  manifest.json            # 引擎/RDKit 版本、任务摘要、创建时间、run_id
  state.sqlite             # 状态 JSON（baseline/labels/branches/attempts/geometries/stage）
  sources/                 # PubChem 原始响应与 index.json
  monomers.json            # 通过校验的单体、canonical SMILES、来源
  discovery-report.json    # 截断标记与各侧数量
  discovery-rejections.json
  candidates.json          # 产物 SMILES、formula、attachment_maps、cv_group、parents 等
  build-report.json        # 候选数、配对枚举数、截断、cv_axis、分组数
  build-rejections.json
  structures/<candidate_id>.mol
  inputs/<candidate_id>.gjf     # 准备阶段预览输入（提交时按环境资源重新生成到 jobs/）
  geometry-report.json          # 每个候选的构象状态/能量/失败原因
  initial-selection.json        # 多样性初始集 ID
  jobs/<candidate_id>/attempt_001/<candidate_id>.gjf|.out|submit.sh
  branches/<algorithm>/round_001/{metrics,predictions,batch,training-labels}.json
  branches/<algorithm>/final/{metrics,predictions,training-labels}.json
  labels.csv
  round-comparison.json
  report.md
  environment.json         # 首次提交保存的环境配置（不含凭据）
  literature/              # oea literature --output 指定的独立目录
```

`manifest.json` 保存工具版本、模板版本、依赖版本、时间和配置摘要。候选记录字段：`id`（结构+模型摘要）、`product_smiles`、`formula`、`attachment_maps`（含 `a_site`、`b_site`、保留/删除原子映射、封端氮/碳映射）、`model`、`feasibility_status=virtual_unverified`、`unspecified_stereo`、`parents`（来源单体 ID 与 SMILES）、`cv_group`、`cv_scope`。来源记录区分 `database_record`、`user_supplied`；原始 PubChem 响应带 URL、参数、时间、sha256。标签记录字段：`id`、`protocol_id`、`attempt`、`log`、`log_digest`、`minimum_verified`、`termination`、`homo_hartree`、`lumo_hartree`、`gap_ev`。拒绝/尝试记录保留原因与证据路径。

`oea literature` 输出 `<sha16>-page-NNNN.txt` 与 `method-evidence.json`（见 `resolution.md`）。

## 结果验收

`gaussian_parser.parse` 验收条件：正常终止唯一且在末尾、route 与任务生成 route 一致、标题与候选 ID 匹配、`Charge=0 Multiplicity=1`、原子数与元素顺序匹配、优化确认、最终 SCF 与优化后几何对应、限制性 R 轨道、有限且正的 HOMO–LUMO gap。gap 使用同一已验收计算的 `(LUMO - HOMO) * 27.211386245988`（Hartree 转 eV）。未验收任务不写入训练标签表，进入拒绝尝试。`minimum_verified` 恒为 `false`（首版不运行频率）。预测、实测、来源、拒绝原因和拒绝尝试表分别保存；报告不能把未计算对象混入实测排名。
