# 审稿修复与通用反应模板实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复 `docs/reviews/SCI_REVIEW.md` 的 B–G 问题与 A 项边界，并将二酐–二胺专用构建器升级为声明式反应模板引擎（支持用户指定/参考文献/联网检索/唯一默认的连接与封端解析），最后在新文件夹保留一次“构建 → Gaussian（本机缺失时用明确标注的模拟器）→ 主动学习筛选”的小规模端到端验证。

**Architecture:** `chemistry.py` 保留兼容接口并委托新的 `templates.py` 通用引擎；内置 5 个声明式 JSON 模板随包发布，用户/Agent 可通过 `template_files` 增加模板；模板内容固化进 `resolved-task.json` 与任务摘要；`config.py` 负责优先级与自动匹配；`workflow.py`/`discovery.py`/`cli.py` 接入；Phase 1 修复分散在 `common.py`、`workflow.py`、`execution.py`、`literature.py`、`discovery.py`、`learning.py`。

**Tech Stack:** Python 3.10+、RDKit 2026.03、NumPy/SciPy/scikit-learn、SQLite、pytest。

**Spec:** `docs/design/2026-12-25-review-fixes-and-generic-reaction-templates-design.md`

## Global Constraints

- 不执行 LLM 生成的代码；模板仅为严格校验的声明式 JSON。
- 保持 schema `0.2` 现有任务、示例和既有测试可用。
- 用户明确指定的连接/封端 > 参考文献 > 联网搜索 > 唯一模板默认；不得静默覆盖用户选择。
- 无真实 Gaussian 时不得声称完成真实 Gaussian 计算；模拟结果必须明确标注。
- 用户未要求 git commit：不创建提交，保留工作区修改。
- Windows 长路径、含空格/中文路径需可用；运行路径在测试中使用短路径 `--basetemp` 或 `tmp_path`。

---

### Task 1: B/E 运行实例身份、执行授权摘要与 manifest

**Files:**
- Modify: `src/organic_electrode/workflow.py` (`plan`, `load_task`, manifest)
- Modify: `src/organic_electrode/execution.py` (`launch`, `target_dir`)
- Modify: `src/organic_electrode/common.py` (如需要 helper)
- Test: `tests/test_pipeline.py`, `tests/test_execution.py`

**Interfaces:**
- Produces: `workflow.scientific_task(task) -> dict`；`workflow.task_digest(task) -> str`；`manifest.json` 字段 `digest_version=2`、`run_id="R-"+uuid4().hex[:16]`、`authorization_history`。
- `plan(task_path, run)` 已存在且科学摘要相同但 `execution.mode` 变化时返回 `{"status": "execution_updated", ...}` 并更新 resolved/request-task 的 `execution`。

- [ ] **Step 1: 写失败测试**

`tests/test_pipeline.py` 增加：
```python
def test_two_runs_with_same_task_get_distinct_instance_ids(tmp_path, task):
    from organic_electrode.common import save_json
    path = tmp_path / "task.json"
    save_json(path, task)
    run_a, run_b = tmp_path / "run_a", tmp_path / "run_b"
    w.plan(path, run_a)
    w.plan(path, run_b)
    a, b = w.read_json(run_a / "manifest.json"), w.read_json(run_b / "manifest.json")
    assert a["run_id"] != b["run_id"]

def test_plan_allows_execution_mode_transition_same_directory(tmp_path, task):
    task["execution"]["mode"] = "prepare_only"
    path = tmp_path / "task.json"; save_json(path, task)
    run = tmp_path / "run"
    w.plan(path, run)
    task["execution"]["mode"] = "execute"
    save_json(path, task)
    result = w.plan(path, run)
    assert result["status"] == "execution_updated"
    assert w.read_json(run / "resolved-task.json")["execution"]["mode"] == "execute"
    assert w.read_json(run / "manifest.json")["authorization_history"][-1]["to"] == "execute"
    task["quantum"] = {"method": "PBE0", "basis": "Def2SVP", "dispersion": "GD3BJ",
                       "solvation": {"model": "SMD", "solvent": "Water"}, "charge": 0,
                       "multiplicity": 1, "optimization_max_cycles": 200, "frequency": False}
    save_json(path, task)
    with pytest.raises(ValueError, match="different task"):
        w.plan(path, run)
```
`tests/test_execution.py` 增加：
```python
def test_local_launch_refuses_existing_target_directory(tmp_path):
    work = tmp_path / "work"; scratch = tmp_path / "scratch"
    work.mkdir(); scratch.mkdir()
    env_value = {"configured": True, "target": "local_computer",
                 "connection": {"method": "local"}, "scheduler": {"kind": "none"},
                 "gaussian": {"executable": "placeholder"}, "work_dir": str(work),
                 "scratch_dir": str(scratch), "resources": {"cores": 1, "memory_gb": 1}}
    executor = Executor(env_value)
    target = executor.target_dir("R-abc", "M-1", 1)
    Path(target).mkdir(parents=True)
    local = tmp_path / "local"; local.mkdir(); (local / "M-1.gjf").write_text("x")
    with pytest.raises(ValueError, match="Target attempt directory already exists"):
        executor.launch(local, target, "M-1")
```
- [ ] **Step 2: 运行测试确认失败**：`python -m pytest tests/test_pipeline.py::test_plan_allows_execution_mode_transition_same_directory tests/test_pipeline.py::test_two_runs_with_same_task_get_distinct_instance_ids tests/test_execution.py::test_local_launch_refuses_existing_target_directory -q --basetemp=../pytest-tmp/t1`。
- [ ] **Step 3: 实现**
  - `workflow.py`: `import uuid`；新增
    ```python
    def scientific_task(task):
        return {k: v for k, v in task.items() if k != "execution"}

    def task_digest(task):
        return digest(scientific_task(task))
    ```
    `plan` 中 manifest：`"digest_version": 2, "run_id": "R-" + uuid.uuid4().hex[:16], "task_digest": task_digest(task)`；存在 manifest 时：
    ```python
    manifest = read_json(run / "manifest.json")
    same = (manifest.get("task_digest") == digest(task) if not manifest.get("digest_version")
            else manifest["task_digest"] == task_digest(task))
    need(same, "Run exists with different task; choose a new directory")
    if manifest.get("digest_version") == 2 and read_json(run / "resolved-task.json")["execution"] != task["execution"]:
        save_json(run / "request.json", original)
        save_json(run / "resolved-task.json", task)
        manifest.setdefault("authorization_history", []).append(
            {"at": now(), "from": previous["execution"]["mode"], "to": task["execution"]["mode"]})
        save_json(run / "manifest.json", manifest)
        return {"status": "execution_updated", "run": str(run)}
    return {"status": "already_planned", "run": str(run)}
    ```
    `load_task` 校验 `task_digest`（旧 manifest 兼容 `digest(task)`）。
  - `execution.py` `launch` 本地：`Path(target).mkdir(parents=True, exist_ok=False)`；捕获 `FileExistsError` 抛 `WorkflowError("Target attempt directory already exists: " + str(target))`。远端：执行 `mkdir -p <parent>` 后 `mkdir <target>`（非 `-p`），失败抛同样错误。
- [ ] **Step 4: 回归测试**：`python -m pytest tests/test_pipeline.py tests/test_execution.py tests/test_config.py -q --basetemp=../pytest-tmp/t1b`。
- [ ] **Step 5: 不提交 git。**

---

### Task 2: C 失败策略/成本报告、D 文献提取修复

**Files:**
- Modify: `src/organic_electrode/config.py` (`screening.failure_policy`)
- Modify: `src/organic_electrode/workflow.py` (`report`)
- Modify: `src/organic_electrode/literature.py`
- Test: `tests/test_pipeline.py`, `tests/test_config.py`, `tests/test_literature.py`

**Interfaces：**
- `screening["failure_policy"] == "global_shared_infeasible"`（默认）。
- `report(run)` 写出的 `round-comparison.json` 增 `global_cost`（对象）、`branch_cost`（每分支列表）；`report.md` 含失败策略/成本摘要。
- `literature.read_references` 未检出状态 `not_detected_in_extracted_text`、`absence_verified=False`、报告字段 `not_detected_is_not_proof_of_absence=True`。

- [ ] **Step 1: 写失败测试**
  - `tests/test_config.py`：默认 `resolve(base_task())[0]["screening"]["failure_policy"] == "global_shared_infeasible"`；未知值报错。
  - `tests/test_literature.py`：
    ```python
    def test_literature_extracts_parenthesized_basis_and_dispersion(tmp_path):
        (tmp_path / "paper.txt").write_text(
            "Geometry optimization used B3LYP/6-31G(d,p) with D3(BJ) in water.", encoding="utf-8")
        task = {"references": [{"id": "p", "kind": "file", "path": "paper.txt", "role": "main_text"}]}
        report = read_references(tmp_path / "task.json", task, tmp_path / "out")
        assert any(v.lower() == "6-31g(d,p)" for v in report["candidate_values"]["quantum.basis"])
        assert not any(v.lower() == "6-31g" for v in report["candidate_values"]["quantum.basis"])
        assert any("d3(bj)" in v.lower() for v in report["candidate_values"]["quantum.dispersion"])
        missing = [e for e in report["evidence"] if e["value"] is None]
        assert missing and all(e["status"] == "not_detected_in_extracted_text" and e["absence_verified"] is False for e in missing)
        assert report["not_detected_is_not_proof_of_absence"] is True
    ```
  - `tests/test_pipeline.py`：完成一次 small run 后 `report = read_json(run/"round-comparison.json")`；断言 `report["failure_policy"] == "global_shared_infeasible"` 及 `global_cost` 含 `unique_attempts`、`accepted_unique`、`failed_unique`，`branch_cost` 每分支含 `logical_queries`、`failed_owned`、`shared_labels_used`。
- [ ] **Step 2: 运行确认失败。**
- [ ] **Step 3: 实现**
  - `config.resolve`：`need(screening.setdefault("failure_policy", "global_shared_infeasible") == "global_shared_infeasible", "Unsupported failure_policy")`。
  - `workflow.report`：计算并写入上述结构；`report.md` 增加段落。
  - `literature.py`：重写 PATTERNS 边界为 `(?<![A-Za-z0-9]) ... (?![A-Za-z0-9])`；顺序长式在前；未检出改为新状态/字段；新增 `reaction.type` 正则（含 imide/imidation/amide/ester/imine/Schiff/polyurethane/urethane）与扩展封端线索（如 `COOH[- ]terminated`、`NH2[- ]terminated`、`OH[- ]terminated`、`NCO[- ]terminated`）。
- [ ] **Step 4: 回归测试**（`test_literature.py`、`test_config.py`、`test_pipeline.py`）。
- [ ] **Step 5: 不提交。**

---

### Task 3: F 长路径、SQLite 关闭、SSH 取回语义、初始集补样

**Files:**
- Modify: `src/organic_electrode/common.py` (`write_text`)
- Modify: `src/organic_electrode/workflow.py` (`state_load`, `state_save`, `prepare`, `advance`)
- Modify: `src/organic_electrode/learning.py` (`diverse_initial`)
- Modify: `src/organic_electrode/execution.py` (`get`, `retrieve`)
- Modify: `src/organic_electrode/gaussian_parser.py`（如无需改则不动）
- Test: `tests/test_pipeline.py`, `tests/test_execution.py`, `tests/test_utils.py`（新建）

**Interfaces：**
- `learning.diverse_initial(rows, size, seed_ids=())`。
- `state["baseline_history"]` 列表；`advance` 返回可含 `replenished`。
- `Executor.get(remote, local)`：成功写入返回 `"ok"`；远端普通缺失返回 `"missing"`；SSH 传输失败抛 `WorkflowError("SSH read failed: ...")`。`retrieve` 保持返回 bool（传输异常向上抛）。

- [ ] **Step 1: 写失败测试**
  - `tests/test_utils.py`：长路径写入（`tmp_path / ("d"*80) / ...` 超过 260 字符）成功读回；`state_save` 后可立即 `os.replace` `state.sqlite`。
  - `tests/test_execution.py`：mock `subprocess.run` 返回 `SimpleNamespace(returncode=255, stdout=b"", stderr=b"ssh: connect to host cluster port 22: Connection timed out")` → `Executor(env).get("a","b")` 抛 `ValueError` 含 `SSH read failed`；返回 `returncode=1, stderr=b"cat: ... No such file"` → 返回 `"missing"`。
  - `tests/test_pipeline.py`：初始集 10 个、让其中一个终态失败，restart 前/后 `advance` 自动补 1 个，`len(state["baseline"]) == 11` 且返回 `replenished` 非空。
- [ ] **Step 2: 运行确认失败。**
- [ ] **Step 3: 实现**
  - `common._win_long_path(path)`：Windows 且绝对路径长度 >= 240 时前缀 `\\?\`（UNC `\\?\UNC\`）；`write_text` 用其处理父目录、临时文件与 `os.replace`。
  - `state_load/state_save` 使用 `contextlib.closing(sqlite3.connect(...))` + `with db:` 提交。
  - `learning.diverse_initial(rows, size, seed_ids=())`：已有 seed 时以其为初始选中集合，逐步扩展；保持确定性。
  - `workflow.prepare` 初始化 `state["baseline_history"] = [{"round": 0, "added": baseline, "reason": "initial"}]`（仅首次）。
  - `workflow.advance`：在 `pending` 为空后，计算 `effective = [i for i in state["baseline"] if i not in failed]`；若 `len(effective) < task["screening"]["initial_samples"]`，从 `ready` 且不在 baseline/labels/failed 的分子补 `min(need, max_candidates-len(baseline), max_job_submissions-len(attempts))` 个，使用 `diverse_initial(remaining_rows, need, seed_ids=[ready rows matching baseline])`；追加到 `state["baseline"]`、记录历史；若新增非空返回 `{"status": "waiting_for_dft", "pending": pending_ids(...), "replenished": added}`。
  - `Executor.get` 传输异常判断（返回码 255 或 stderr 关键词）；`retrieve` 转 `"ok" -> True`、`"missing" -> False`。
- [ ] **Step 4: 回归测试**（`test_pipeline.py`、`test_execution.py`、`test_utils.py`）。
- [ ] **Step 5: 不提交。**

---

### Task 4: G 增量多样性选择、漏斗统计、A 文档与合并重复提示

**Files:**
- Modify: `src/organic_electrode/discovery.py` (`select_diverse`, `discover_component`, `PubChem`)
- Modify: `src/organic_electrode/workflow.py` (`discover`, `build`)
- Modify: docs (README/chemistry.md 等，见 Task 8)
- Test: `tests/test_discovery.py`

**Interfaces：**
- `select_diverse(records, limit, smiles_key="smiles")` O(N) 内存；确定性。
- `discover_component(component, client, template=None, stats=None)`（第三/四参数可选；默认内置酰亚胺化模板）。
- `discovery-report.json["funnel"][side]`；`build-report.json["funnel"]` 与 `merged_duplicate_products`。

- [ ] **Step 1: 写失败测试**
  - `test_select_diverse_handles_large_input_without_matrix`：生成 1500 个简单二胺 SMILES 变体（可用已提供列表循环改名？确保合法结构；如用 `N`+`C`*n+`N` 与苯环取代 1000+ 合法结构可生成 `"Nc1ccc(N)cc1"` 类不同? 用 `"NCC...N"` 不行重复去重；可用 `Cc1ccc(N)cc1N` 带不同烷基长度? 简单构造 1200 个合法二胺：`f"{prefix}c1ccc(N)cc1N"` 其中 prefix 为不同烷基链 SMILES —— 注意合法性；或直接使用 `[f"NCC{'C'*i}N" for i in range(...)]` 只有有限长度但都合法，数量 1200 需要词法合成 `NCC...N` 中 C 链长 1..1200 合法（SMILES 长度大但 ok）。断言 len==limit、骨架覆盖合理、耗时 < 10s。)
  - `test_discover_component_populates_funnel_stats`：既有 stub 调用加 `stats={}` 断言 `raw_records==4`、`unique_valid==1`、`rejected==2`、`selected==1`、`cap==2`、`selection=="diverse_scaffold_and_fingerprint"`。
  - `test_build_report_records_merged_duplicate_products`：苯二胺三种异构体 + NTCDA 构建，`merged_duplicate_products > 0` 且 `candidate_count == len(unique)`。
- [ ] **Step 2: 运行确认失败。**
- [ ] **Step 3: 实现**
  - `select_diverse`：指纹/分组缓存；组代表：组大小 <= 1000 时逐行累加 `BulkTanimotoSimilarity` 求中位（argmax sum，并列取首个），>1000 取首成员；`max_similarity = np.full(n, -np.inf)`；选代表：若 `len(reps) >= limit` 先选 `sorted(reps)[0]`，否则按升序加入全部代表；随后循环：`available = [i for i in range(count) if not chosen[i] and (i in candidate_set if candidates else True)]`——按旧逻辑 fill(candidates) 需维护 `candidate_pool`；用 `np.array` 计算 `similarity[available]` 的方式改为每选一点 `sims = BulkTanimotoSimilarity(fps[selected[-1]], fps)` 更新全局 `max_similarity`，再在 pool 中选 `argmin(max_similarity)`（并列取最小索引/原顺序）。
  - `discover_component`：支持模板角色校验（Task 6 定义的 `validate_monomer(...template=...)` 先写为可选参数，本任务内先让模板参数缺省为 None 并在实现中导入 `templates.default_template()`；与 Task 6 接口对齐）；填充 `stats`。
  - `workflow.discover` 写入 funnel；`build` 记录 `merged_duplicate_products` 与 funnel。
- [ ] **Step 4: 回归测试**。
- [ ] **Step 5: 不提交。**

---

### Task 5: 声明式模板引擎核心 `templates.py`

**Files:**
- Create: `src/organic_electrode/templates.py`
- Create: `src/organic_electrode/templates/__init__.py`? 注意包名冲突：数据目录命名为 `src/organic_electrode/template_data/`（避免与模块 `templates.py` 同名导入问题）。
- Create: `src/organic_electrode/template_data/*.json`（Task 6）
- Test: `tests/test_templates.py`（新建）

**Interfaces（后续任务依赖）：**
- `class TemplateError(ValueError)`
- `load_template(obj_or_path, source) -> dict`（校验并补全规范化字段）
- `validate_template_dict(data) -> dict`
- `builtin_templates() -> dict[str, dict]`（键 template_id）
- `load_user_template_file(path, relative_to) -> dict`
- `infer_template(components, templates) -> (template, origin_note)`
- `sites(mol, role_spec, template) -> list[dict]`
- `validate_monomer(smiles, role_label, template, aromatic=False) -> str`
- `construct(a_smiles, b_smiles, template, max_products=32) -> (rows, truncated)`
- `validate_template_file(path) -> report dict`

- [ ] **Step 1: 写失败测试**（覆盖 schema 正反例 + 位点/操作/计量）
  - 构造最小模板 dict（二酸–二胺）通过 `validate_template_dict`；未知字段、未知 op、`site_atoms` 越界、`required_sites` 与分子实际位点数不符、`formula_delta` 错误、`add_atom` 重复 id 均抛 `TemplateError`。
  - 用该模板 `construct("O=C(O)CCC(=O)O","NCCN")` 得到 `C6H12N2O3`、一个产物。
  - 双键模板（亚胺）`construct("O=Cc1ccc(C=O)cc1","NCCN")` → `C10H12N2O`。
  - 原酰亚胺化模板（Task 6 文件）由 `chemistry.construct` 回归。
- [ ] **Step 2: 运行确认失败。**
- [ ] **Step 3: 实现**
  - 校验：顶层允许键 `schema_version, template_id, model_id, title, roles, coupling, capping, formula_delta, trace, validation_examples`；`site_atoms` 值唯一非负且 < SMARTS 原子数（运行时用匹配长度检查）；`roles` 必须恰有 `a`,`b`，label 非空且不同；`constraints` 允许 `disjoint_sites`(bool), `ring_atoms`, `ring_sizes`, `exclude_smarts`；op 校验见 spec 2.2；选择器语法 `a.<name>` / `b.<name>`（coupling），`<role>.<name>`（capping），trace `a.coupled.<name>`/`a.unused.<name>`/`add.<id>`。
  - `sites(mol, role_spec, template)`：`GetSubstructMatches(site_smarts, uniquify=True)`；按原子集合去重；exclude_smarts 交集过滤；ring_atoms/ring_sizes 检查；返回值列表每项 `{name: atom_idx}`；要求数量 == `required_sites` 且位点原子集合两两不交；错误消息包含 role label 与数量。
  - `construct`：`molecule()` 净化（同旧 `chemistry.molecule` 逻辑：单片段、中性、无自由基、无同位素/虚原子、清映射）；Kekulize；CombineMols；赋映射号；2×2 位点组合：
    - `_apply_ops(rw, ops, selector_map, added)`：先解析所有目标索引（原索引+偏移）；按 ops 执行：`bond`（已有键 `SetBondType`，无则 `AddBond`）、`add_atom`（AddAtom、SetAtomicNum、SetNumExplicitHs、SetNoImplicit、SetAtomMapNum、建 bonds）、`set_hydrogens`（SetNumExplicitHs、SetNoImplicit）、`add_hydrogens`（GetTotalNumHs + delta，clamp? delta negative allowed；<0 报错）、`delete_atom`（记录 map 号后按索引降序 RemoveAtom）；新增原子在删除前添加，删除仅针对原分子或明确引用。
    - selector_map 构建：coupling: `a.<name> -> a_site[name]`, `b.<name> -> b_site[name] + n_a`；capping for role r: `<r>.<name> -> 未使用位点（另一 site）[name] + offset`；仅允许该 role 或 add id；`add.<id>` 在 trace 使用新增原子映射号。
    - Sanitize；校验单片段/中性/无自由基；`delta = atom_counts(built) - atom_counts(a) - atom_counts(b)`；与模板 `formula_delta`（缺省 0）逐元素相等（忽略 0 值）；`Chem.AssignStereochemistry`; 去重 `key = canonical(built)`；path 记录 `a_site,b_site,deleted_atom_maps,added_atom_maps,coupled_atom_maps,mapped_product_smiles` + trace 字段（`trace` 中非列表标量映射：selector → map number；`deleted_atom_maps` 自动；如 template trace 有 `deleted_atom_maps` 忽略自定义，始终自动收集）。
  - `infer_template`：按角色 label 匹配；多个候选用显式 SMILES 验证消歧；返回 origin 字符串 `"auto_inferred_unique_supported_template"` 或抛 `TemplateError`（消息列出候选 IDs/角色）。
  - `validate_template_file`：加载 JSON → `validate_template_dict` → 逐例 `construct(..., template)` 校验非空且全部产物 formula == expected_formula → 返回报告。
- [ ] **Step 4: 运行 `tests/test_templates.py`（除依赖 Task 6 的内置文件外）。**
- [ ] **Step 5: 不提交。**

---

### Task 6: 5 个内置模板、`chemistry.py` 兼容委托、pyproject 包数据

**Files:**
- Create: `src/organic_electrode/template_data/dianhydride-diamine-imidization-v1.json` 及其他 4 个 JSON
- Modify: `src/organic_electrode/chemistry.py`
- Modify: `pyproject.toml` (`[tool.setuptools.package-data]`)
- Test: `tests/test_chemistry.py`, `tests/test_templates.py`

**Interfaces（参数与值）：**
- 内置模板 ID/model/角色/例子按 spec 2.4 表：
  - `dianhydride-diamine-imidization-v1` / `ab-nh-ch-capped-v1` / `dianhydride`,`diamine`
  - `diacid-diamine-amide-v1` / `ab-amide-open-v1` / `diacid`,`diamine`
  - `dialdehyde-diamine-imine-v1` / `ab-imine-open-v1` / `dialdehyde`,`diamine`
  - `diisocyanate-diol-urethane-v1` / `ab-urethane-open-v1` / `diisocyanate`,`diol`
  - `diacid-diol-ester-v1` / `ab-ester-open-v1` / `diacid`,`diol`
- `chemistry.MODEL`/`REACTION` 等于内置默认模板的 model_id/template_id；`construct(a,b,max_products=32,template=None)`、`validate_monomer(smiles, role, aromatic=False, template=None)`、`sites(mol, role, template=None)` 保持旧调用可用。

- [ ] **Step 1: 写/扩充失败测试**
  - 对 5 个模板各用 spec 2.4 示例验证产物分子式、去重与 `attachment_maps`；酰胺/亚胺/聚氨酯/聚酯模板验证末端基团保留（如产物 SMILES 含 `C(=O)O`/`[NH2]`/`C=N`/`NC(=O)O`/`C(=O)O` 等 substructure）。
  - 原 `tests/test_chemistry.py` 全部不改动仍通过（NTCDA-001 精确图、PMDA/NTCDA/BTDA 多二胺、attachment_maps 兼容字段）。
  - `sites`/`validate_monomer` 旧签名（role="dianhydride"/"diamine"）仍工作。
- [ ] **Step 2: 运行确认失败。**
- [ ] **Step 3: 实现**
  - 写 5 个 JSON（字段值按 spec 2.2/2.4；二酐模板 `site_atoms` 顺序 `c1,o1,bridge,c2,o2`、`trace` 指定 `retained_amine_map`/`ch_carbon_map`/`nh_nitrogen_map`）。
  - `chemistry.py`：`MODEL`/`REACTION` 保留；`molecule`/`canonical`/`atom_counts`/`scaffold`/`geometry` 保留；`sites`/`validate_monomer`/`construct` 委托 `templates.py`（默认加载内置默认模板）；`TemplateError` 继承 `ValueError`，旧 `pytest.raises(ValueError)` 继续有效。
  - `pyproject.toml`：
    ```toml
    [tool.setuptools.package-data]
    organic_electrode = ["template_data/*.json"]
    ```
- [ ] **Step 4: 回归测试** `python -m pytest tests/test_chemistry.py tests/test_templates.py -q --basetemp=../pytest-tmp/t6`。
- [ ] **Step 5: 不提交。**

---

### Task 7: 配置、检索、工作流、CLI 接入通用模板与来源优先级

**Files:**
- Modify: `src/organic_electrode/config.py`
- Modify: `src/organic_electrode/discovery.py` (`PubChem` class queries、`discover_component`)
- Modify: `src/organic_electrode/workflow.py` (`plan`, `discover`, `build`, `prepare`, `manifest`)
- Modify: `src/organic_electrode/cli.py`
- Test: `tests/test_config.py`, `tests/test_cli.py`, `tests/test_discovery.py`, `tests/test_pipeline.py`, `tests/test_templates.py`

**Interfaces：**
- `config.resolve(task, base_dir=None)` 返回 `(resolved, origins)`；resolved 含 `resolved_template`、`screening.failure_policy`、`resolution.connection_source`/`evidence` 默认值。
- `workflow.plan` 传 `base_dir=Path(task_path).resolve().parent`；manifest 增 `template_id/template_digest/template_source/python_version/platform/connection_source`；`resolution-report.json` 增 `connection_source/evidence/connection_priority`。
- CLI 新子命令 `templates`、`template validate <file>`；`capabilities` 增 `templates` 列表。

- [ ] **Step 1: 写失败测试**
  - `test_config.py`：现有 `base_task()` 仍自动推断默认模板（origins 前缀不变）；显式 `reaction_template: "diacid-diamine-amide-v1"` + roles 改为 `diacid`/`diamine` 可解析且 `model.template=="ab-amide-open-v1"`；角色不匹配报错；`resolution.connection_source` 非法值报错；`references` 来源无 `references` 报错；`web_search` 来源无 web 证据报错；`template_files` 相对路径加载自定义模板；重复 ID 拒绝；多候选无法消歧时报歧义；显式 `explicit_overrides["reaction_template"]` 覆盖 auto。
  - `test_cli.py`：`capabilities` 返回 5 个内置模板；`oea templates` 成功；`oea template validate` 对有效/无效文件返回 0/2。
  - `test_pipeline.py`：用自定义模板文件跑 `plan→discover→build→prepare`；`manifest` 含模板摘要；原有 fixture 流程保持通过。
- [ ] **Step 2: 运行确认失败。**
- [ ] **Step 3: 实现**
  - `config.py`：允许任务顶层 `template_files`；`resolve(task, base_dir=None)` 加载内置 + 用户模板（路径相对 `base_dir`，缺失/越界路径拒绝；ID 不得与内置/彼此重复）；实现优先级（explicit > 文献引用模式要求证据 > auto 角色匹配 + SMILES 消歧 > 报错）；`model.template` 默认取 `template.model_id`；`resolved_template` 内含 `definition/source/digest`；`connection_source`/`evidence` 校验与默认值；保留 `MODEL`/`REACTION` 导入供测试。
  - `discovery.py`：`PubChem.__init__(..., class_queries=None)` 合并；`discover_component` 使用模板角色、填充 stats、类别查询来自模板+内置；默认模板兼容旧调用。
  - `workflow.py`：plan 传 base_dir 并写 manifest 扩展字段与 resolution-report；discover 用 `task["resolved_template"]` 构造 PubChem 类别查询与校验、写 funnel；build 用 `construct(..., template=...)`、写漏斗与 `merged_duplicate_products`；prepare 初始 baseline_history。
  - `cli.py`：`templates` 列表；`template validate` 调用 `validate_template_file`；`capabilities` 增模板列表。
- [ ] **Step 4: 回归测试**（config/cli/discovery/pipeline/templates）。
- [ ] **Step 5: 不提交。**

---

### Task 8: 文档与 Skill 更新

**Files:**
- Modify: `README.md`, `README.en.md`, `docs/architecture.md`, `docs/portability.md`, `docs/usage.md`, `docs/usage.en.md`, `docs/validation.md`
- Modify: `skills/organic-electrode-design/SKILL.md` 及 `references/*.md`
- Create: `skills/organic-electrode-design/references/reaction-templates.md`

- [ ] **Step 1: 文档修改**
  - 说明通用模板、5 个内置模板、schema、操作语义、LLM 编写与 `oea template validate` 流程、禁止执行生成代码。
  - 明确连接/封端优先级（用户指定 > 参考文献 > 联网搜索 > 唯一模板默认）与 `connection_source`/`evidence` 记录方式；Agent 回复需列出来源依据。
  - 更新 Phase 1 行为：`execution.mode` 同目录授权转换；`failure_policy` 与成本报告；文献未检出状态 `not_detected_in_extracted_text`；长路径、初始补样、SSH 语义；PubChem 有界快照与漏斗/覆盖率表述；有限模型封端边界、`merged_duplicate_products`。
  - `skills/organic-electrode-design/SKILL.md`：支持任意用户给定单体类别，内置模板未覆盖时按优先级编写模板并验证；不得把模拟测试描述为真实 Gaussian。
- [ ] **Step 2: 运行 `python scripts/validate_design.py`（短路径）确认示例仍有效；必要时新增通用模板示例 `examples/`。**
- [ ] **Step 3: 不提交。**

---

### Task 9: 小规模端到端验证（保存在新文件夹）

**Files:**
- Create: 新目录 `e2e/simulated/`（最终整理进仓库，可随 GitHub 发布；含 `task.json`、`env.json`、`run/`、`e2e_report.md`、`run_e2e.py`）

**背景与限制：**
- 本机检查结果：`C:/G16W`、`C:/g16w`、`~/Gaussian` 为空目录，PATH 无 `g16`/`g09`，无可用 Gaussian 许可/包装器。因此端到端使用项目测试中的模拟执行器（明确标注 `SIMULATED_GAUSSIAN`，不声称真实 Gaussian/真实 DFT）。同时先运行 `oea doctor` 以记录环境缺失情况；若运行前发现真实 Gaussian 可用，则改用真实本地环境执行同一任务。

- [ ] **Step 1: 设计小任务**：选择通用模板之一（例如 `diacid-diamine-amide-v1` 或原 `dianhydride-diamine-imidization-v1`），构建 ≥10 个候选（保证主动学习最少 10 个标签与 ≥2 骨架组），`max_candidates≈14`、`initial_samples=10`、`batch_size=2`、`max_rounds=2`、`max_job_submissions≈30`、`max_concurrent_jobs=2`、`num_conformers=1`（加速），运行 `oea plan/discover/build/prepare`。
- [ ] **Step 2: 运行完整循环**：用脚本调用 `workflow.submit/collect/advance` + 模拟执行器输出 Gaussian 格式日志（真实 route/原子/坐标/轨道格式，明确 gap 为模拟值），循环至 `complete`；生成 `labels.csv`、`report.md`、`round-comparison.json`。
- [ ] **Step 3: 记录报告**：在新文件夹写 `e2e_report.md`，列出命令、候选数、标签数、分支结果、失败/重试、模板/连接来源证据、本机 Gaussian 缺失证据及“仅模拟验证流程、不代表真实 DFT/材料性能”的声明。
- [ ] **Step 4: 总验收**：`python -m pytest -q --basetemp=../pytest-tmp/full` 全部通过；`python scripts/validate_design.py`；检查工作区变更清单。

---

## Self-Review

- Spec 覆盖：Phase 1 B/E (Task 1)、C/D (Task 2)、F (Task 3)、G/A (Task 4)、Phase 2 模板引擎/5 模板/配置/来源优先级/CLI/文档/端到端（Task 5–9）。无遗漏。
- 占位符：未使用 TBD/TODO；Task 9 的动态任务参数在 Step 1 明确取值。
- 类型/接口一致性：`resolve(task, base_dir=None)`、`construct(..., template=None)`、`discover_component(..., template=None, stats=None)`、`TemplateError` 在前后任务一致。
- 备注：Task 4/7 与 Task 5 的模板接口有前后依赖，执行顺序固定为 1→9。
