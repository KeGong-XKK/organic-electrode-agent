# 审稿问题修复与通用声明式反应模板设计

日期：2026-12-25  
基线：`docs/reviews/SCI_REVIEW.md`（审查提交 `2377097`）  
范围：Phase 1 修复审稿 B–G 项及 A 项文档边界；Phase 2 将二酐–二胺专用构建器升级为“声明式反应模板引擎”，支持用户给定单体类别、自动匹配或显式指定连接方式，并允许 Agent（LLM）按声明式 JSON 编写新模板、由确定性引擎校验执行。

## 0. 约束与兼容性

- 保持现有任务 schema `0.2` 可读：现有示例、测试与 `examples/ntcda-diamines.json` 等不要求手工迁移。
- 保持 `chemistry.py` 公开接口 `MODEL`、`REACTION`、`construct`、`sites`、`validate_monomer`、`geometry`、`scaffold` 的既有调用方式可用（新增可选参数）。
- 保持现有结果字段：`product_smiles`、`formula`、`attachment_maps`（含 `retained_amine_map`、`ch_carbon_map`、`nh_nitrogen_map`、`deleted_atom_maps`、`mapped_product_smiles`）、`model`、`feasibility_status`、`unspecified_stereo`。
- 引擎只解释执行声明式模板 JSON，不执行 LLM 生成的任意代码。真实 Gaussian 端到端验证仍由用户在自身环境完成，不在本设计范围内声称完成。
- 本轮不实现：超过两个单体角色、A–B–A 多聚拓扑、单对单体多个连接位点同时成键、多步串联反应、Python 插件模板。

## 1. Phase 1：审稿问题修复

### 1.1 B 运行实例身份与目标目录冲突

现状：`workflow.plan` 的 `run_id = "R-" + digest(task)[:16]` 只由科学任务摘要生成；两个不同本地运行目录、同一任务会映射到同一远端 `work_dir/<run_id>/...` 目录，`Executor.launch` 还允许覆盖已有目录与输入输出。

设计：

- `manifest.json` 中区分：
  - `task_digest`：科学任务摘要（见 1.2，去掉 `execution`）。
  - `run_id`：运行实例 ID，`"R-" + uuid4().hex[:16]`，每次 `plan` 新建运行目录时生成一次，持久化在 manifest 中，后续阶段只读该值。
- `Executor.launch` 不允许复用已有目标目录：
  - 本地：`Path(target).mkdir(parents=True, exist_ok=False)`；已存在则抛出 `WorkflowError("Target attempt directory already exists: ...")`。
  - 远端：先确保父目录存在，再用不带 `-p` 的 `mkdir` 创建目标目录；非零返回即视为冲突并抛错。然后才上传输入。
- 本地 `jobs/<id>/attempt_NNN` 目录仍由 workflow 创建；确保 attempt 号在该运行内唯一。
- 不再把“相同任务可复用目标目录”当作特性；如未来需要共享计算缓存，另行设计带内容校验的缓存层。

测试：同一任务分别 plan 到两个目录，`run_id` 不同、`target_dir` 不同；向已存在的目标目录 launch 抛错；现有 pipeline 测试仍通过。

### 1.2 E 准备到执行的可审计授权转换

现状：`execution.mode` 参与 `digest(task)`；`prepare_only` 计划后把同一任务改为 `execute` 再 plan 报 `Run exists with different task`，与 README 操作冲突。

设计：

- 定义科学任务视图 `scientific_task(task)`：解析后的任务去掉顶层 `execution` 字段后的副本。`task_digest = digest(scientific_task(task))`；manifest 记录 `"digest_version": 2`。`load_task` 按此校验；旧 manifest 无 `digest_version` 时回退旧算法 `digest(task)` 以兼容已有运行目录。
- `plan` 遇到已存在 run：
  - 科学摘要相同、仅 `execution.mode` 变化：允许原地更新 `resolved-task.json`、`request.json` 的 `execution.mode`；在 manifest 追加 `authorization_history` 条目（`at`、`from`、`to`）；返回 `{"status": "execution_updated", ...}`。
  - 其他任何解析后字段变化仍报 `Run exists with different task; choose a new directory`。
- 提交/重启仍同时要求解析后 `execution.mode == "execute"` 与 CLI `--execute`；不因允许改 mode 放宽授权。
- 更新 README/docs/usage：无需复制新运行目录；可修改任务 JSON 的 `execution.mode` 后在原目录重新运行 `oea plan`/`oea run --execute`，或直接第一次就以 `execute` 计划。

测试：先 `prepare_only` plan，再同目录改 `execute` plan 成功并记录历史；改 `quantum.method` 仍拒绝；`oea run` 准备后切 mode 可沿用同一目录。

### 1.3 C 跨分支失败共享策略显式化与成本报告

现状：成功标签按分支归属隔离正确；`failed_ids()` 是全局集合，某分支的终态失败会从所有分支候选池移除。实现用于节省实际计算，但未在配置与报告中显式声明。

设计（选择“明确全局共享可行域”方案，避免引入跨分支重试同一分子的新尝试编号与预算语义）：

- `screening.failure_policy` 新增，默认且当前唯一支持值 `"global_shared_infeasible"`：所有分支共享已确认终态失败的不可行集合；另一值留作未来扩展，遇到未知值报错。在解析报告/文档/`report.md` 中写明该实验条件及“分支预测与成功标签独立，失败/可行域与 DFT 结果共享”。
- 不改变现有 `failed_ids` 语义，但在 `workflow.report` 输出成本与分支统计：
  - 全局：`unique_molecules_attempted`、`unique_attempts`（总提交尝试数）、`accepted_unique`、`failed_unique`、`retried_attempts`、`failed_attempts`、`failure_policy`。
  - 每分支：`logical_queries`（baseline + 本分支已选 ID 数）、`accepted_owned`、`failed_owned`、`shared_labels_used`（本分支 owned ID 中同时被至少一个其他分支选中且已获得成功标签的数量，即跨分支复用的成功 DFT 结果数）。
  - 写入 `round-comparison.json` 与 `report.md` 摘要表；保留现有字段不变。
- 文档 `active-learning.md` 说明该条件，并建议论文同时报告分支逻辑查询数与全局去重 DFT 数。

测试：分支 A 失败的对象从 B 候选池排除且报告体现共享策略与失败归属；现有失败测试继续通过。

### 1.4 D 文献提取正则与状态语义

现状：`literature.py` 在右括号后使用 `\b`，导致 `6-31G(d,p)` 被降级匹配成 `6-31G`，`D3(BJ)` 漏检；未匹配项记 `not_reported`，把“未检出”当“论文未报告”。

设计：

- 统一用前后非字母数字 lookaround（`(?<![A-Za-z0-9]) ... (?![A-Za-z0-9])`）替代会与括号/连字符冲突的 `\b`；基组备选顺序保持长式在前（`6-31(?:1)?\+?\+?G\((?:d(?:,p)?|p)\)` 在 `6-31G` 前）；色散包含 `D3\(BJ\)`、`D3\(BJ\)` 空格/大小写变体由 `re.I` 处理。
- 未检出条目状态改为 `not_detected_in_extracted_text`，并附 `absence_verified: false`；报告顶层增加说明 `not_detected_is_not_proof_of_absence: true`。文档/README 同步。
- 保留 `requires_context_review` 等字段。

测试：输入 `Geometry optimization used B3LYP/6-31G(d,p) with D3(BJ) in water.` 时，`quantum.basis` 候选含 `6-31G(d,p)`（不降级），`quantum.dispersion` 含 `D3(BJ)`；未检出项状态为新状态且带 `absence_verified=false`。

### 1.5 F 边界与可靠性

- **Windows 长路径原子写**：`common.write_text` 在 Windows 上对绝对路径长度达到阈值（240）时自动使用 `\\?\` 扩展长度前缀（UNC 用 `\\?\UNC\`），目录创建、临时文件、`os.replace` 均使用前缀路径。新增测试在 `tmp_path` 下构造 >260 字符的嵌套路径写文件并读回。
- **初始集补样**：
  - `learning.diverse_initial(rows, size, seed_ids=())` 支持以已有初始集为种子继续最远点采样（向后兼容）。
  - `workflow.advance` 在无 pending 后、训练前检查：初始集中未终态失败的分子数（pending 已清空，因此即已接受标签数）< `initial_samples`。从 ready、未选中、未失败分子中按确定性最远点补足，最多补到 `min(initial_samples, max_candidates 剩余, max_job_submissions 剩余)`；写入 `state["baseline"]`、`state["baseline_history"]`，返回 `waiting_for_dft` 带新 pending 和 `replenished` 列表。仍然不足 10 个有效标签或 2 个分组时训练报原错误。
  - `prepare` 记录初始 `baseline_history` 首条。
  - 测试：初始 10 个中 1 个终态失败后，advance 自动补 1 个新候选并等待 DFT。
- **SSH 取回语义**：`Executor.get` 区分传输异常与远端无文件。SSH 返回码 255 或 stderr 含连接类错误（`ssh:`、`Connection refused/timed out`、`Host key verification failed`、`Permission denied`、`Could not resolve hostname`）时抛 `WorkflowError("SSH read failed: ...")`；普通非零（如 `cat: No such file`）返回 `None`/False 表示缺失。`retrieve` 对传输异常向上抛出，`collect` 因此不把对象标为终态失败。
  - 测试：mock `subprocess.run` 返回 255 → 抛错；返回 1 且 stderr 为 No such file → retrieve False，在 closed 情况下 collect 记 `output_missing_after_completion`。
- **SQLite 连接关闭**：`state_load`/`state_save` 用 `contextlib.closing(sqlite3.connect(...))`，事务提交后显式关闭；测试在 Windows 下写入后可立即 `os.replace` 数据库文件。
- **真实 Gaussian 边界文档**：`docs/validation.md`/README 明确模拟执行器闭环不等于真实 SSH/PBS/Slurm/Gaussian 端到端验证；树模型测试缩减树数仅验证流程。
- **A 项文档边界**：README/chemistry.md/`report.md` 明确 N–H/C–H 有限模型会消除被封端位点位置信息（邻/间/对苯二胺得同一产物）；`build-report.json` 增加 `merged_duplicate_products`（不同母体对被合并到同一唯一产物的计数）提示样本数按唯一结构统计；模型敏感性验证作为论文工作流建议，不改变当前默认模板。Phase 2 模板允许不同封端策略（例如保留末端基团）以缓解该局限，但需单独验证。

### 1.6 G 大规模检索内存与漏斗统计

- 重写 `discovery.select_diverse` 为 O(N) 内存增量算法：
  - 先按骨架分组；每组代表取组内中位相似度最大者（组内逐行累加，峰值内存 O(组大小)；组大小超过 1000 时退化为输入顺序首成员并记录在文档），避免构造 N×N 矩阵。
  - 最远点填充时只维护 `max_similarity[N]` 与 `chosen[N]`，每选一点做一次 `BulkTanimotoSimilarity` 并更新；初始代表集为空时取候选首项作为起点（O(N)，不再计算代表间全矩阵）。
  - 输出语义保持：骨架覆盖优先、随后最大最小 Tanimoto、确定性顺序。
  - 测试：小规模下断言与原逻辑等价的骨架覆盖/多样性性质；新增较大输入（如 3000 条）快速完成且不出现内存爆炸（经算法审查与运行时间断言）。
- 漏斗统计：
  - `discover_component(component, client, template=None, stats=None)` 可选填充 `stats`：`input_entries`、`raw_records`、`rejected`、`unique_valid`、`cap`、`selected`、`truncated`、`request_limit`、`selection`。
  - `workflow.discover` 将每侧 `funnel` 写入 `discovery-report.json`；`build-report.json` 增加 `funnel`: `pairs_considered`、`pair_failures`、`unique_products`、`selected`、`merged_duplicate_products`、`truncated`。
  - 文档明确检索是带 `MaxRecords` 上限的候选快照（`max(cap*20, 100)`），不能表述为“覆盖 PubChem 全部合格单体”或“材料空间全覆盖”。

## 2. Phase 2：通用声明式反应模板

### 2.1 总体架构

新增模块 `src/organic_electrode/templates.py`（模板 schema 校验、注册表、角色/位点匹配、自动模板推断、通用 `construct` 执行、计量校验）与包内数据目录 `src/organic_electrode/templates/*.json`（随包安装，`pyproject.toml` 配置 package-data）。`chemistry.py` 保留公共 API 并委托通用引擎；`config.py` 解析模板与角色；`discovery.py` 使用模板角色约束；`workflow.py` 把解析后的模板嵌入 `resolved-task.json` 并记入 manifest。

### 2.2 模板 JSON schema（`schema_version: "0.1"`）

严格校验，未知字段拒绝。字段如下：

```json
{
  "schema_version": "0.1",
  "template_id": "diacid-diamine-amide-v1",
  "model_id": "ab-amide-open-v1",
  "title": "二酸–二胺酰胺化有限模型（保留末端 COOH/NH2）",
  "roles": {
    "a": {
      "label": "diacid",
      "site_smarts": "[CX3](=[OX1])[OX2H1]",
      "site_atoms": {"c": 0, "o": 1, "oh": 2},
      "required_sites": 2,
      "constraints": {"disjoint_sites": true},
      "class_queries": {"dicarboxylic_acid": {"kind": "smarts", "query": "..."}}
    },
    "b": {
      "label": "diamine",
      "site_smarts": "[N;X3;H2;+0]-[#6]",
      "site_atoms": {"n": 0, "c": 1},
      "required_sites": 2,
      "constraints": {"disjoint_sites": true,
                      "exclude_smarts": ["[N]-[C,S,P](=[O,S,N])"]}
    }
  },
  "coupling": {
    "operations": [
      {"op": "bond", "between": ["b.n", "a.c"], "order": 1},
      {"op": "delete_atom", "target": "a.oh"},
      {"op": "set_hydrogens", "target": "b.n", "count": 1}
    ],
    "formula_delta": {"H": -2, "O": -1}
  },
  "capping": {"a": [], "b": []},
  "formula_delta": {"H": -2, "O": -1},
  "trace": {"retained_amine_map": "b.coupled.n"},
  "validation_examples": [
    {"a": "O=C(O)CCC(=O)O", "b": "NCCN", "expected_formula": "C6H12N2O3"}
  ]
}
```

语义：

- `roles` 固定两个槽位 `a`/`b`，对应任务 `components.a`/`components.b`；`label` 为用户单体类别名（须在模板内唯一）。
- 位点匹配：用 `site_smarts` 取全部子结构匹配（`uniquify=True`），按匹配原子集合去重；`site_atoms` 把名字映射到匹配元组下标（下标只能递增/唯一且对应真实原子）。过滤：
  - `exclude_smarts`：任一排除模式匹配与位点原子集合有交集则丢弃该位点（如排除酰胺氮）。
  - `constraints.ring_atoms` + `constraints.ring_sizes`：要求这些位点原子同处于一个指定尺寸的环（二酐的 c1/bridge/c2 在 5/6 元环）。
  - `disjoint_sites`（默认 true）：最终位点间原子集合必须两两不相交，且位点数必须恰好等于 `required_sites`，否则给出明确拒绝原因。
- 操作语言（`operations`）：
  - `bond`：`between` 两个选择器，`order` 1/2/3；已有键则改键级，无则新建。
  - `delete_atom`：删除选择器指向的重原子（其相连氢随之删除；记录被删原子映射号）。
  - `add_atom`：新增原子 `id`（唯一）、`element`、`hydrogens`、`bonds`（`to` 选择器、`order`）；映射号顺序追加。
  - `set_hydrogens`：设置显式氢数为绝对值并 `NoImplicit`。
  - `add_hydrogens`：相对现有总氢数增减并 `NoImplicit`。
  - 选择器：偶联操作中 `a.<atom>` / `b.<atom>` 指两侧被选中的偶联位点；封端操作 `capping.<role>` 中该 role 的选择器指该侧的未反应位点；`trace` 使用全限定 `a.coupled.<atom>` / `a.unused.<atom>` / `add.<id>`。
- 流程：先 Kekulize 两个单体，给原原子赋映射号（A 前 B 后），枚举 2×2 偶连位点组合；每个组合依次应用 coupling 操作、对 a/b 未用位点分别应用 `capping.a`/`capping.b`、再 `SanitizeMol`；校验单连通、中性、无自由基、元素计数变化 == `formula_delta`（`Counter(产物加H) - Counter(A加H) - Counter(B加H)` 的非零项），且元素计数与 `formula_delta` 精确一致（缺省键为 0）。引擎强制校验顶层 `formula_delta`；`coupling.formula_delta` 是可选说明字段，用于记录偶联步骤的预期变化，不单独强制校验。校验失败给出原因并拒绝该组合；若所有组合都无效按错误返回。
- 去重：对清空映射号的异构 SMILES 规范化去重，保留全部 `attachment_maps`；每条记录含 `template_id`、`model`（`model_id`）、`a_site`、`b_site`、`deleted_atom_maps`、`added_atom_maps`、`coupled_atom_maps`、模板 `trace` 指定的兼容字段、`mapped_product_smiles`。排序后按 `max_products_per_pair` 截断并返回 `truncated`。
- `validation_examples`：每个例给出两侧 SMILES 与期望产物分子式；`oea template validate` 构建并核对至少生成一个产物且全部产物分子式等于 `expected_formula`。

### 2.3 解析与自动推断

- 任务新增可选字段：
  - `template_files`: 相对任务文件路径的本地模板 JSON 列表（`config.resolve(task, base_dir=...)` 解析；`workflow.plan` 传入任务目录）。
  - `reaction_template`: 模板 ID（可显式指定；或在 `resolution.explicit_overrides` 中指定）。
- 加载顺序：内置模板 → 任务 `template_files` 模板（校验 schema、ID 不得与内置或其他文件重复）。解析后把选中模板完整对象写入 resolved task 的 `"resolved_template"`（含来源 `"source": "builtin:<path>"` 或 `"file:<relative path>"` 与内容摘要 `"digest"`），并随科学任务摘要固化（模板变化即要求新运行）。
- 自动选择（`resolution.mode: auto|hybrid` 且未显式给出 `reaction_template`）：
  1. 先按角色标签筛选：模板 `roles.a.label == components.a.role` 且 `roles.b.label == components.b.role` 的模板。
  2. 若候选多于 1：用任务中显式给出的 SMILES 输入（单值或 list 中的 smiles 项）分别按候选模板对应角色位点校验；保留全部显式 SMILES 均通过验证的模板。
  3. 恰好 1 个则选中，`origins["reaction_template"] = "auto_inferred_unique_supported_template"`；0 个报错列出可用模板及角色组合；仍多个则报歧义错误，提示显式指定 `reaction_template` 或提供 `template_files`（例如同为二酸–二胺时酰胺与其它路线需用户明确）。绝不静默猜测。
- `manual/literature` 模式要求显式 `reaction_template`（或 `explicit_overrides`），缺失报 `Unresolved or unsupported reaction template`。
- 角色校验：`components.a.role` / `components.b.role` 必须分别等于选中模板的 `roles.a.label` / `roles.b.label`；不匹配时报错并提示可用角色对。
- `model.template`：auto/hybrid 或 `allow_template_defaults` 时默认取模板 `model_id` 并记录来源；显式值与 `model_id` 不一致则拒绝。
- 兼容性：现有任务角色为 `dianhydride`/`diamine` → 唯一匹配内置酰亚胺化模板，行为与原实现一致；现有测试与示例无需改动。

### 2.3.1 连接与封端方式的解析优先级（用户指定 > 参考文献 > 联网搜索 > 唯一模板默认）

新增任务可选字段（位于 `resolution` 下）：

- `resolution.connection_source`：取值 `"user_specified"`、`"references"`、`"web_search"`、`"template_default"`（默认 `"template_default"` 以兼容旧任务）。
- `resolution.evidence`：来源证据列表，每项为对象：`kind`（`"user"`/`"literature"`/`"web"`）、`note`、可选 `citation`、`url`、`doi`、`source_id`、`pdf_page`、`quote`、`retrieved_at`、`query`。

优先级与执行方式：

1. **用户明确指定连接/封端方式**：用户指定模板 ID（`reaction_template`）、自定义模板文件（`template_files`）、封端/模型设置或 `explicit_overrides` 时，必须按用户指定执行；不得被文献或自动推断覆盖。`connection_source: "user_specified"`，证据至少一条 `kind:"user"`（可选）。引擎现有“显式覆盖优先”规则保证这一点。
2. **用户未指定但提供了参考文献**：Agent 运行 `oea literature`，阅读抽取的页文本/图表，确认文献中的连接化学与封端/有限模型定义，然后选择匹配的内置模板、通过 `template_files` 编写对应模板，或使用 `explicit_overrides` 写入核实后的设置；记录 `resolution.mode: "literature"` 或 `"hybrid"`、`connection_source: "references"`，并在 `resolution.evidence` 中记录 `kind:"literature"`、`source_id`、`pdf_page`、`quote`。引擎规则：该来源要求 `references` 非空；`oea literature` 同时新增 `reaction.type`（酰亚胺/酰胺/酯/亚胺/聚氨酯等）与扩展封端线索正则辅助定位（仍仅作线索，不自动决定协议）。文献所述连接若引擎/模板不支持，应明确报告不支持，不静默替换。
3. **无用户指定、也无参考文献**：Agent 使用联网搜索工具检索该单体类别的计算建模文献/方法（例如重复单元、端基封端、有限模型与连接化学惯例），整理并保存检索证据（`resolution.evidence` 中 `kind:"web"`，含 `query`、`url`/`doi`、`quote`、`retrieved_at`；可另存检索笔记文件到运行目录）。基于证据选择内置模板或编写自定义模板，设置 `connection_source: "web_search"`。若检索结果冲突或不足以确定连接/封端，或联网失败，不得臆造：报告冲突/失败并请用户确认；仅在角色标签能唯一确定内置模板且用户未反对时可退回 `template_default` 并明确告知。
4. **默认回退**：仅在上述均无结果且内置模板按角色唯一匹配时，使用 `template_default`（现有 auto 推断行为）；多匹配仍报歧义。

引擎校验与记录：

- `config.resolve` 校验 `connection_source` 合法；`references` 来源要求 `task["references"]` 非空；`web_search` 来源要求 `resolution.evidence` 中至少一条 `kind:"web"` 且含 `url` 或 `query`；`connection_source` 与 `mode:"manual"` 冲突时不静默覆盖。
- `resolution-report.json` 增加 `connection_source`、`evidence`、`connection_priority` 摘要；`manifest.json` 增记 `connection_source`；`report.md` 说明连接/封端来源及证据数。
- Agent（Skill）对用户回复必须给出连接/封端决策依据（用户指定、文献页码或联网来源），并区分“文献/网页证据”与“引擎模板默认值”。

### 2.4 内置模板（5 个）

| template_id | model_id | roles a/b label | 连接化学 | 封端策略 | 示例与期望分子式 |
| --- | --- | --- | --- | --- | --- |
| `dianhydride-diamine-imidization-v1` | `ab-nh-ch-capped-v1` | `dianhydride` / `diamine` | 酸酐+伯胺成酰亚胺（两键、删桥氧、N 脱 2H） | a 未用酸酐→N–H 酰亚胺；b 未用 NH2 删 N 补 H | NTCDA+乙二胺 `C16H10N2O4`；PMDA+乙二胺 `C12H8N2O4` |
| `diacid-diamine-amide-v1` | `ab-amide-open-v1` | `diacid` / `diamine` | 羧酸+胺成酰胺（删 OH，N 2H→1H） | 均保留末端 COOH/NH2（空操作） | 丁二酸+乙二胺 `C6H12N2O3` |
| `dialdehyde-diamine-imine-v1` | `ab-imine-open-v1` | `dialdehyde` / `diamine` | 醛+胺成亚胺（删 O，C–N 键级 2，N 2H→0H） | 均保留末端 CHO/NH2 | 对苯二甲醛+乙二胺 `C10H12N2O` |
| `diisocyanate-diol-urethane-v1` | `ab-urethane-open-v1` | `diisocyanate` / `diol` | 异氰酸酯+醇加成（N=C→N–C，N 加 H，O 去 H，C–O 成键） | 均保留末端 NCO/OH | HDI+乙二醇 `C10H18N2O4` |
| `diacid-diol-ester-v1` | `ab-ester-open-v1` | `diacid` / `diol` | 羧酸+醇成酯（删酸 OH，醇 O 去 H，C–O 成键） | 均保留末端 COOH/OH | 丁二酸+乙二醇 `C6H10O5` |

说明：

- 新模板默认采用“保留未反应端基”的封端策略，保留位点位置信息，避免 A 项 C–H 封端消除位置异构的问题；仅原酰亚胺化模板保留 N–H/C–H 封端以兼容既有结果。
- 二酐模板 `trace` 指定兼容字段，使现有 NTCDA-001 图回归测试继续通过。
- 内置模板的 `validation_examples` 同时作为 `oea template validate` 与测试算例。

### 2.5 检索、构建与工作流接入

- `discovery.discover_component(component, client, template=None, stats=None)`：默认使用内置酰亚胺化模板，按 `component.role` 查找模板角色 label 并校验单体；`aromatic=True` 行为保留（仅 diamine 类查询）。模板角色的 `class_queries` 合并进 `PubChem` 的类别查询表，支持自定义类别检索。
- `workflow.build` 调用 `construct(..., template=task["resolved_template"])`，输出记录包含模板 ID/模型 ID；`build-report.json` 包含 `template_id`、漏斗统计与合并重复计数。
- `workflow.discover` 写每侧 `funnel` 与模板类别查询使用情况。
- manifest 增记 `template_id`、`template_digest`、`template_source`、`python_version`、`platform`，便于复现。
- `capabilities` 返回 `templates` 列表（ID、角色标签、model_id、来源 builtin/custom）并保留原有键。

### 2.6 CLI 与 Agent（LLM）模板推断工作流

- 新 CLI：
  - `oea templates`：列出内置模板摘要。
  - `oea template validate <template.json>`：schema 校验 + 运行 `validation_examples` + 分子式核对，输出 JSON（`valid`、`template_id`、`examples`、错误原因）；退出码与现有 CLI 一致（0/2）。
- Skill/README 新增“新单体类别/连接方式”流程：
  1. 按 2.3.1 优先级确定连接/封端：用户指定 > 参考文献 > 联网搜索 > 唯一模板默认。需要模板时，Agent 向用户说明单体角色、反应官能团、成键/离去基团、封端策略与目标有限模型假设。
  2. Agent 按 schema 写 `templates/<template_id>.json`（含 `site_smarts`、`site_atoms`、`operations`、`formula_delta`、`validation_examples`）。
  3. 运行 `oea template validate`，按错误迭代（SMARTS 原子顺序、位点数、键级、氢数、分子式不守恒等）。
  4. 任务中写 `template_files: ["templates/...json"]`，设置两侧 `role` 为模板 label；显式 `reaction_template` 或交给 auto；并填写 `resolution.connection_source` 与 `resolution.evidence`。
  5. 先运行准备流程（`oea run ...` 不提交计算），检查 `build-report.json`、`geometry-report.json`、拒绝记录并向用户报告假设与证据；经用户确认后才进入 Gaussian 计算。
- Agent 必须说明：模板由 LLM 推断并经过引擎结构与计量校验，但不等于量子化学或实验验证；不支持的连接/周期/多步协议应明确报告。

### 2.7 文档更新

- 新增 `skills/organic-electrode-design/references/reaction-templates.md`：schema 字段、操作语义、5 个内置模板、编写示例、常见错误与验证流程。
- 更新 README / README.en、`docs/architecture.md`、`docs/portability.md`、`docs/usage*.md`、`skills/.../SKILL.md`、`references/chemistry.md`、`references/contracts.md`、`references/resolution.md`、`references/active-learning.md`：通用模板、LLM 推断流程、Phase 1 行为变化（授权转换、失败策略、`not_detected`、长路径、初始集补样、漏斗与覆盖表述）。
- SKILL 明确不再只支持二酐–二胺：内置 5 类，其他类别由 Agent 按声明式 schema 补充并经 `oea template validate` 验证。

## 3. 测试计划

Phase 1：
- 运行身份与目标目录冲突、已有目录 launch 拒绝。
- `execution.mode` 原地授权转换、摘要校验仍阻止科学变更。
- 失败策略报告/共享条件。
- 文献括号记号提取与 `not_detected` 语义。
- Windows 长路径写入、初始集补样、SSH 传输异常 vs 缺失、SQLite 关闭可重命名。
- 增量 `select_diverse` 覆盖/多样性/规模测试、funnel 与 merged 计数。

Phase 2：
- 模板 schema 正反例（未知字段、错误操作、原子引用不存在、位点数不足/重叠、分子式不守恒）。
- 5 个内置模板各自示例分子式、`truncated`、`attachment_maps` 与去重；原 NTCDA/PMDA/乙二胺等既有回归测试保持通过。
- 自动推断：按角色标签唯一推断；显式 SMILES 消歧；无匹配/多匹配报错；自定义模板文件加载与重复 ID 拒绝；角色标签不匹配拒绝；`model.template` 与模板一致校验。
- 自定义模板端到端：写模板文件 → `oea template validate` → `oea plan/run` 准备流程产生候选与 GJF。
- 连接来源优先级：显式 `reaction_template`/override 不被 auto 覆盖；`connection_source` 校验（`references` 需非空参考文献、`web_search` 需 web 证据）；`resolution-report.json` 与 manifest 记录来源与证据。
- CLI `templates` 与 `template validate`、`capabilities` 模板列表。
- 文档示例与 `scripts/validate_design.py` 保持通过。

## 4. 风险与回滚

- 模板引擎重构以委托方式接入，保留 `chemistry.py` 原接口与回归测试；若通用引擎行为与旧模板不一致，以旧测试为回归基准修正。
- 自动推断采取“唯一才选、否则报错”，避免多模板下误选化学体系。
- 自定义模板路径仅读取本地仓库/任务目录 JSON，不执行代码；schema 严格校验。
- 科学主张边界保持保守：有限模型 gap、虚拟可合成性、未做频率验证等声明继续保留。
