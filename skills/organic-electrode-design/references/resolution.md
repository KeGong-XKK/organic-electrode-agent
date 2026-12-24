# 用户规则、自动判断与文献方法解析

状态：解析逻辑已在 `src/organic_electrode/config.py` 实现；文献文本抽取与证据报告已在 `src/organic_electrode/literature.py` 实现；最终协议判断由 Agent/使用者复核完成。

## 四种规则来源

- `manual`：使用者指定连接位点/模型/封端或计算方法。显式值经过结构与参数校验；错误规则返回解释，不强行执行。`reaction_template` 必须显式给出；`model`/`quantum` 缺失字段只有在 `allow_template_defaults=true` 时才补模板默认值，否则报错。
- `auto`：在已验证模板集合内自动判断。当前只支持一种二酐–二胺模板：`reaction_template` 缺失时自动设为 `dianhydride-diamine-imidization-v1`，`model.template` 缺失时自动设为 `ab-nh-ch-capped-v1`，并在 `resolution-report.json` 的 `field_defaults` 中记录 `auto_inferred_unique_supported_template`。其余 model/quantum 字段仍需显式给出或允许模板默认值。不发明新的反应/封端规则；连接位点组合由构建器自动枚举并按结构去重。
- `literature`：从用户提供的论文与补充信息提取规则。未写明字段保持未解决，不填入“论文常用参数”。
- `hybrid`：逐字段合并用户、文献与模板；用户明确指定值优先。`auto` 的判断能力与 `allow_template_defaults` 同样适用；文献描述与模板范围不一致时给出不支持状态，不能静默更换化学体系。

来源优先级：当前用户明确值 > 已核实且适用于当前对象的文献证据 > 已验证模板的声明默认值。仅当配置允许 `allow_template_defaults=true` 时才补模板默认值；每次补值保留来源。冲突文献不通过优先级自动消解，除非用户选定主文献或该文献明确更正另一文献。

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
  - `evidence`：每条匹配含 `field`、`value`、`source_id`、`pdf_page`、`locator`（含 `pdf_page`、`printed_page` 与附近文本中的 `Figure/Fig./Scheme/Table` 标识）、前后 120 字符 `evidence_excerpt`、`status="requires_context_review"`、`applicability="unresolved"`；未报告的关键字段有 `value=null`、`status="not_reported"` 条目；
  - `candidate_values`：按字段汇总的候选字符串；
  - `potential_conflicts`：同一字段出现多个候选值的列表；
  - `automatic_protocol_resolution: false` 与下一步说明。

当前正则覆盖的字段：`quantum.method`（B3LYP、PBE0、CAM-B3LYP、ωB97X-D、M06-2X、M06、B3PW91、HSE06、TPSS、PBE 等）、`quantum.basis`（def2-SVP/TZVP/TZVPP、6-31G 系列、cc-pVXZ 等）、`quantum.solvation.model`（SMD/IEFPCM/PCM/CPCM）、`quantum.solvation.solvent`（常见溶剂名）、`quantum.dispersion`（GD3BJ、D3(BJ)、GD3、D3 correction、Grimme）、`quantum.optimization`、`quantum.frequency`、`quantum.charge`、`quantum.multiplicity`、`model.template_hint`、`software.version`。这些是粗略线索，必须结合上下文复核；正则不能证明论文确实对当前有限模型使用了该设置。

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

## 不确定项与执行边界

自动判断得到唯一受支持模板时可继续，标记推断来源。多个连接位点对应不同有效产物时按任务枚举预算生成候选，不必逐一询问。模型拓扑、封端或自旋仍无法确定且会改变计算对象时，保存备选并询问关键选择；其余不依赖的检索和资料整理可以继续。

提交前要求计算对象和协议已解析，符合引擎支持范围。未解决的结构图、缺失的关键协议或不支持的周期模型阻止相关计算，不阻止输出阅读报告。
