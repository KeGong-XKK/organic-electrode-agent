# 声明式反应模板与连接/封端解析

状态：已在 `src/organic_electrode/templates.py` 与 `src/organic_electrode/template_data/` 实现；5 个内置模板随包发布。模板是严格校验的 JSON 数据，引擎只解释执行声明的原子操作，**不执行任何 LLM 生成的代码**。

## 1. 连接与封端方式的解析优先级

1. **用户明确指定**：任务给出 `reaction_template`、`template_files`、`model.template` 或 `resolution.explicit_overrides` 时，按用户指定执行，不被自动推断覆盖。记录 `resolution.connection_source: "user_specified"`。
2. **参考文献**：用户未指定但提供了 `references` 时，Agent 运行 `oea literature <task.json> --output <run>/literature`，阅读逐页文本/图表确认文献所用的连接化学与封端/有限模型定义，再选择内置模板、用 `template_files` 编写匹配模板，或用 `explicit_overrides` 写入核实后的设置。记录 `resolution.mode: "literature"` 或 `"hybrid"`、`connection_source: "references"`，并在 `resolution.evidence` 中加入 `{"kind": "literature", "source_id": "...", "pdf_page": ..., "quote": "...", "note": "..."}`。`connection_source: "references"` 要求 `references` 非空且至少有 `kind: "literature"` 的证据。文献连接若不被支持，应明确报告“不支持”，不得静默替换。
3. **联网搜索**：没有用户指定、也没有参考文献时，Agent 使用联网搜索工具检索该单体类别/连接化学的计算建模惯例（重复单元、端基封端、有限模型）。将检索证据写入 `resolution.evidence`：`{"kind": "web", "query": "...", "url": "...", "doi": "...", "quote": "...", "retrieved_at": "...", "note": "..."}`（联网检索至少需 `url` 或 `query`），设置 `connection_source: "web_search"`。若结果冲突、不足或联网失败，应报告并请用户确认；不得臆造连接或封端方式。
4. **唯一模板默认**：仅当上述均未给出且按单体角色标签能唯一匹配内置模板时才使用 `template_default`（`resolution.mode: "auto"|"hybrid"`）。多候选时用任务中的显式 SMILES 进一步消歧；仍不唯一则报歧义，要求显式 `reaction_template` 或 `template_files`。

`resolution-report.json` 记录 `connection_source`、`connection_priority`、`evidence` 与所选模板的来源/摘要；`manifest.json` 记录 `connection_source`、`template_id`、`template_digest`、`template_source`。Agent 回复用户时必须说明连接/封端的依据（用户指定、文献页码或网页来源），并区分证据与模板默认值。

## 2. 内置模板

| template_id | model_id | roles a / b | 连接化学 | 封端策略 | 验证示例（分子式） |
| --- | --- | --- | --- | --- | --- |
| `dianhydride-diamine-imidization-v1` | `ab-nh-ch-capped-v1` | `dianhydride` / `diamine` | 酸酐 + 伯胺形成酰亚胺（两键、删桥氧、N 脱 2H） | a 未用酸酐→N–H 酰亚胺；b 未用 NH2 删 N 补 H | NTCDA + 乙二胺 `C16H10N2O4`；PMDA + 乙二胺 `C12H8N2O4` |
| `diacid-diamine-amide-v1` | `ab-amide-open-v1` | `diacid` / `diamine` | 羧酸 + 胺形成酰胺（删 OH，N 2H→1H） | 保留末端 COOH / NH2 | 丁二酸 + 乙二胺 `C6H12N2O3`；对苯二甲酸 + 对苯二胺 `C14H12N2O3` |
| `dialdehyde-diamine-imine-v1` | `ab-imine-open-v1` | `dialdehyde` / `diamine` | 醛 + 胺形成亚胺（删 O，C–N 双键，N 2H→0H） | 保留末端 CHO / NH2 | 对苯二甲醛 + 乙二胺 `C10H12N2O` |
| `diisocyanate-diol-urethane-v1` | `ab-urethane-open-v1` | `diisocyanate` / `diol` | 异氰酸酯 + 醇加成（N=C→N–C，N 加 H，O 去 H） | 保留末端 NCO / OH | HDI + 乙二醇 `C10H18N2O4` |
| `diacid-diol-ester-v1` | `ab-ester-open-v1` | `diacid` / `diol` | 羧酸 + 醇形成酯（删酸 OH，醇 O 去 H） | 保留末端 COOH / OH | 丁二酸 + 乙二醇 `C6H10O5` |

注意：`ab-nh-ch-capped-v1` 的 C–H 封端会删除二胺第二个氨基并补 H，因此邻/间/对苯二胺会得到同一产物；该模型不能区分被封端消除的连接位置效应，样本数须按唯一计算结构统计。新模板默认保留未反应端基，避免该信息丢失；但仍属于有限计算模型，需独立验证。

## 3. 模板 JSON schema（`schema_version: "0.1"`）

顶层字段（未知字段拒绝）：

| 字段 | 说明 |
| --- | --- |
| `schema_version` | 必须为 `"0.1"` |
| `template_id` / `model_id` | 标识符，`[A-Za-z][A-Za-z0-9_-]*` |
| `title` / `notes` | 可选说明 |
| `roles.a` / `roles.b` | 恰好两个角色槽位，分别对应任务 `components.a` / `components.b` |
| `coupling` | `{"operations": [...], "formula_delta": {...}}`（偶联操作与可选说明性计量变化） |
| `capping.a` / `capping.b` | 各角色未反应位点的封端操作列表（可空 `[]`） |
| `formula_delta` | 必需；整个 A+B→产物的元素变化（如 `{"H": -2, "O": -2}`），引擎用于元素守恒强制校验 |
| `trace` | 可选；把选择器映射为兼容输出字段（例如 `retained_amine_map`） |
| `validation_examples` | `[{"a": SMILES, "b": SMILES, "expected_formula": "..."}]`；`oea template validate` 运行并核对全部产物分子式 |

角色字段：

- `label`：用户单体类别标签（模板内唯一；须与任务 `components.*.role` 一致）。
- `site_smarts`：反应位点 SMARTS。
- `site_atoms`：位点原子名字 → SMARTS 匹配下标（0 起）。
- `required_sites`：每个单体必须恰有的位点数（内置模板为 2）。
- `constraints`：`disjoint_sites`（默认 true）、`ring_atoms` + `ring_sizes`（要求这些原子同处指定尺寸环）、`exclude_smarts`（与位点原子有交集的匹配禁止该位点，例如排除酰胺氮/羧酸 OH）。
- `class_queries`：可选，模板提供的 PubChem 类别查询 `{名称: {"kind": "smarts"|"substructure", "query": "..."}}`。

操作（`operations` 中按顺序执行，删除在所有操作结束时统一执行）：

- `{"op":"bond","between":["b.n","a.c"],"order":1|2|3}`：已有键则改键级，否则新建。
- `{"op":"delete_atom","target":"a.oh"}`：删除重原子及其相连氢；记录被删原子映射号。
- `{"op":"add_atom","id":"cap_n","element":"N","hydrogens":1,"bonds":[{"to":"a.c1","order":1}]}`：新增带指定显式氢与键的原子。
- `{"op":"set_hydrogens","target":"b.n","count":1}`：设置绝对显式氢数并禁用隐式氢。
- `{"op":"add_hydrogens","target":"b.c","delta":1}`：相对总氢数增减；若前序成键/删键改变隐式价，建议优先用 `set_hydrogens` 明确最终氢数。

选择器：

- 偶联操作：`a.<atom>` / `b.<atom>` 指被选中的偶联位点原子。
- 封端操作 `capping.a`：选择器用 `a.<atom>` 指 **a 侧未反应位点**；`capping.b` 同理。只允许本角色位点原子或此前已定义的 `add.<id>`。
- `trace`：`a.coupled.<atom>`、`a.unused.<atom>`、`b.coupled.<atom>`、`b.unused.<atom>`、`add.<id>`。

构建语义：对两侧每个位点组合，先 Kekulize、赋映射号、应用偶联与两侧封端操作，再净化；校验单连通、中性、无自由基、元素计数变化精确等于 `formula_delta`；按去映射 SMILES 去重并保留全部 `attachment_maps`；`max_products_per_pair` 超限返回 `truncated=true`。

## 4. 编写与验证新模板（Agent / LLM 流程）

当用户要求的单体类别或连接方式不在内置模板中时：

1. 按第 1 节优先级确认连接/封端依据（用户指定 > 参考文献 > 联网搜索 > 唯一默认）；向用户说明模型的有限性假设。
2. 在任务目录写模板 JSON，如 `templates/<template_id>.json`；至少提供两个验证示例与期望分子式。
3. 运行校验并迭代：
   ```bash
   oea template validate templates/<template_id>.json
   oea templates
   ```
   `template validate` 检查 schema、位点数/约束、原子操作可执行性、元素守恒与示例分子式；退出码 0 表示通过，2 表示无效并给出原因。
4. 在任务 JSON 中写 `"template_files": ["templates/<template_id>.json"]`，把两侧 `role` 设为模板的 `label`；显式给 `reaction_template` 或交给 `auto`（角色标签唯一时自动匹配）。填写 `resolution.connection_source` 与 `resolution.evidence`。
5. 先运行准备流程（不提交 Gaussian）：
   ```bash
   oea plan task.json --output runs/new-system
   oea discover --run runs/new-system
   oea build --run runs/new-system
   oea prepare --run runs/new-system
   ```
   检查 `build-report.json`（`template_id`、漏斗、`merged_duplicate_products`、截断）、`geometry-report.json`、拒绝记录与 `resolution-report.json`，向用户报告假设、证据与产物；用户确认后才进入计算。

常见错误：SMARTS 原子下标与 `site_atoms` 不一致；位点数不等于 `required_sites` 或位点原子重叠；`formula_delta` 未计含水/离去基团/显式氢变化；先成键后 `add_hydrogens` 导致隐式氢已变化（用 `set_hydrogens`）；`trace` 指向被删除原子。

## 5. 范围限制

- 当前模板固定两个角色槽位 `a`/`b`、每个产物一对单体的单次连接（枚举 2×2 位点组合）；不支持三个以上单体类型、A–B–A 多聚链、单对多位点同时成键或多步串联反应。
- 模板仅生成虚拟有限计算模型（`feasibility_status=virtual_unverified`），不代表已验证的合成路线或真实聚合物结构。
- 元素守恒与连通性校验不等于量子化学或实验验证；是否可用于论文主张仍需方法敏感性、多构象/频率/应用性质等验证。
