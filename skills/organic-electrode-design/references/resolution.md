# 用户规则、自动判断与文献方法解析

状态：解析逻辑已在 `src/organic_electrode/config.py` 实现；文献文本抽取与证据报告已在 `src/organic_electrode/literature.py` 实现；最终协议判断由 Agent/使用者复核完成。

## 四种规则来源

- `manual`：使用者指定连接位点/模型/封端或计算方法。显式值经过结构与参数校验；错误规则返回解释，不强行执行。`reaction_template` 必须显式给出；`model`/`quantum` 缺失字段只有在 `allow_template_defaults=true` 时才补模板默认值，否则报错。
- `auto`：在模板集合（内置 + `template_files`）内自动判断。按组件角色标签匹配模板；多个候选时用显式 SMILES 进一步校验消歧；恰好唯一时设置 `reaction_template`、`model.template` 和 `resolved_template`，在 `resolution-report.json` 的 `field_defaults` 中记录 `auto_inferred_unique_supported_template`；无匹配、多候选或显式 SMILES 不兼容时报错并列出模板/角色组合，要求显式指定或编写模板。其余 model/quantum 字段仍需显式给出或允许模板默认值。不发明新的反应/封端规则；连接位点组合由构建器自动枚举并按结构去重。
- `literature`：从用户提供的论文与补充信息提取规则。未写明字段保持未解决，不填入“论文常用参数”。
- `hybrid`：逐字段合并用户、文献与模板；用户明确指定值优先。`auto` 的判断能力与 `allow_template_defaults` 同样适用；文献描述与模板范围不一致时给出不支持状态，不能静默更换化学体系。

**连接与封端方式优先级（必须遵守）**：用户明确指定（`connection_source: "user_specified"`，显式 `reaction_template`/`template_files`/`model.template`/`explicit_overrides`）> 用户提供参考文献（`connection_source: "references"`，Agent 阅读抽取页文本/图表后确定连接与封端，并用 `resolution.evidence` 的 `literature` 条目记录来源页码/摘录）> 联网搜索相关计算建模惯例（`connection_source: "web_search"`，记录 `web` 证据：query、url/doi、quote、retrieved_at；冲突或不足时报告并询问用户，不得臆造）> 唯一内置模板默认（`template_default`，仅在角色唯一匹配时）。`references` 要求 `references` 非空且至少一条 literature 证据；`web_search` 要求至少一条含 url 或 query 的 web 证据；`user_specified` 要求存在显式连接/模板设置。`resolution-report.json` 记录 `connection_source`、`connection_priority` 与 `evidence`，manifest 记录 `connection_source`。

来源优先级（字段值）：当前用户明确值 > 已核实且适用于当前对象的文献证据 > 联网检索的计算证据 > 已验证模板的声明默认值。仅当配置允许 `allow_template_defaults=true` 时才补模板默认值；每次补值保留来源。冲突文献不通过优先级自动消解，除非用户选定主文献或该文献明确更正另一文献。

`resolution.explicit_overrides` 是字段路径到值的映射（例如 `quantum.method`、`quantum.solvation.solvent`、`model.template`），在解析时先应用、再补默认值；将显式覆盖写入任务 JSON 是实现手动覆盖和“文献核实后填写”的主要方式。

## 文献输入与 `oea literature`

接受本地 PDF、正文与 SI 配对、用户提供的文本（`.txt`/`.md`）、以及有可访问全文的 DOI/URL。只有 DOI 或摘要时记录 `full_text_required`，不能宣称已核对计算细节。路径相对任务文件解析；读取前记录文件摘要（sha256）和来源。

执行：

```bash
oea literature task.json --output runs/lit
```

输出：

- `runs/lit/<sha16>-page-0001.txt` 等：逐页抽取文本（PDF 文本不可读时标记 `ocr_or_visual_reading_required`）。
- `runs/lit/method-evidence.json`：
  - `sources`：文件/DOI 来源、页数、sha256、抽取状态；
  - `evidence`：每条匹配含 `field`、`value`、`source_id`、`pdf_page`、`locator`（含 `pdf_page`、`printed_page` 与附近文本中的 `Figure/Fig./Scheme/Table` 标识）、前后 120 字符 `evidence_excerpt`、`status="requires_context_review"`、`applicability="unresolved"`；未在抽取文本中检出的关键字段有 `value=null`、`status="not_detected_in_extracted_text"`、`absence_verified=false` 条目（报告顶层 `not_detected_is_not_proof_of_absence: true`：未检出 ≠ 论文未报告）；
  - `candidate_values`：按字段汇总的候选字符串；
  - `potential_conflicts`：同一字段出现多个候选值的列表；
  - `automatic_protocol_resolution: false` 与下一步说明。

当前正则覆盖的字段：`quantum.method`、`quantum.basis`（含括号记号如 `6-31G(d,p)`、`6-311+G(d,p)`，不回退成 `6-31G`）、`quantum.solvation.model`、`quantum.solvation.solvent`、`quantum.dispersion`（含 `D3(BJ)`）、`quantum.optimization`、`quantum.frequency`、`quantum.charge`、`quantum.multiplicity`、`model.template_hint`（含保留端基/封端线索）、`reaction.type`（imide/amide/ester/imine/urethane 等）、`software.version`。这些是粗略线索，必须结合上下文复核；正则不能证明论文确实对当前有限模型使用了该设置。

## Agent 复核流程

1. 运行 `oea literature`，记录实际打开的文件与页码。
2. 阅读抽取页文本（必要时查看结构图/补充材料）；确认方法、基组、色散、溶剂、优化/频率、电荷与多重度、软件版本以及有限模型/封端方式。
3. 对论文先优化后单点、TD-DFT 光学带隙、周期性结构、开放壳层、或频率验证等当前引擎不支持的协议，明确报告不支持，不机械塞入单段优化 route。
4. 将确认的字段写入任务 JSON 的 `resolution.explicit_overrides`（及 `resolution.mode: "literature"` 或 `"hybrid"`）；在回复中给出页码/证据。缺失字段保持未解决；若用 `allow_template_defaults` 补齐，说明是“基于文献并补全参数的方案”，不是严格复现。
5. 扫描件或纯图像结构需 OCR/视觉复核，OCR 字符串不能直接当作已校验 SMILES。

## 提取内容类别

| 类别 | 字段 |
| --- | --- |
| 化学连接 | 两类单体、官能团、连接位点、反应类型、结构式 |
| 有限模型 | 单体/低聚体/周期结构、链长、端基、构象、立体与质子化 |
| 电子结构 | 电荷、多重度、泛函、基组、色散、溶剂与模型 |
| 计算流程 | 构象预筛、几何优化、单点修正、频率验证、软件版本 |
| 数值设置 | SCF/几何阈值、积分网格、相对论或赝势设置（如有） |
| 目标定义 | HOMO/LUMO 轨道差、光学激发能、基本能隙或周期带隙 |

合成温度/催化剂等实验条件可另存，但不得填入量化计算协议。光学带隙、TD-DFT 激发能、ΔSCF 基本能隙不直接作为轨道差标签。

## 计算方法的澄清与优先级

正式任务前必须询问用户计算方法/基组/色散/溶剂/优化收敛是否指定（`SKILL.md` 预检第 4 项）：

1. 用户显式指定 -> 写入 `quantum` 或 `resolution.explicit_overrides`，按原值执行，不静默替换。
2. 用户未指定但有参考文献 -> `oea literature` 抽取并由 Agent 核对页码/摘录，确认是适用于当前有限模型的单段优化协议后写入 `explicit_overrides` 与 `resolution.evidence`（`kind: "literature"`）。文献为两阶段优化+单点、TD-DFT、周期模型、开放壳层或频率协议时报告不支持，不强行映射。
3. 用户未指定且无参考文献 -> Agent 联网检索常用计算方案并给出证据，或向用户说明引擎模板默认值（例如 B3LYP/Def2SVP/GD3BJ/SMD 水）；在用户确认后写入 `allow_template_defaults`/覆盖值并记录 `resolution.evidence` 与 `resolution-report.json` 来源。**不得**把测试专用简化协议（如 HF/STO-3G + Loose + CalcFC）用于正式任务。

## 不确定项与执行边界

自动判断得到唯一受支持模板时可继续，标记推断来源。多个连接位点对应不同有效产物时按任务枚举预算生成候选，不必逐一询问。模型拓扑、封端或自旋仍无法确定且会改变计算对象时，保存备选并询问关键选择；其余不依赖的检索和资料整理可以继续。

提交前要求计算对象和协议已解析，符合引擎支持范围。未解决的结构图、缺失的关键协议或不支持的周期模型阻止相关计算，不阻止输出阅读报告。
