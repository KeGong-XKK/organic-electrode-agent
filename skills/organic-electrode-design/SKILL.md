---
name: organic-electrode-design
description: Design organic-electrode candidates from two user-specified reactive monomer classes (built-in dianhydride/diamine, diacid/diamine, dialdehyde/diamine, diisocyanate/diol, diacid/diol; or a declarative template authored by the agent). Resolve connection/capping from user specification, supplied references or web search, search PubChem, build finite A-B models, run Gaussian HOMO-LUMO gap calculations, and screen low-gap candidates with four-branch active learning.
---

# Organic electrode design

## What this skill drives

This skill drives the `organic-electrode-agent` engine (`oea` CLI, Python package `organic_electrode`). The engine implements:

- Declarative reaction-template engine (`src/organic_electrode/templates.py`): strictly validated JSON templates define reactive-site SMARTS, atom-edit operations, capping and element balance; the engine never executes generated code. Built-in templates: `dianhydride-diamine-imidization-v1`, `diacid-diamine-amide-v1`, `dialdehyde-diamine-imine-v1`, `diisocyanate-diol-urethane-v1`, `diacid-diol-ester-v1`; users/agents can add templates via `template_files`.
- PubChem discovery by name, SMILES, CID or class query, with provenance, caching, truncation flags and funnel statistics.
- ETKDGv3 + MMFF94s conformer generation and Gaussian input generation.
- Gaussian log acceptance and HOMO-LUMO gap extraction (optimization-only, neutral closed-shell singlet).
- Local, SSH and already-on-server execution with direct, PBS and Slurm scheduling.
- Active learning with `ridge`, `tanimoto_krr`, `random_forest` and `extra_trees` branches by default.
- Literature text-page extraction and regex evidence for the agent to review.

Check the installed engine first if unsure:

```bash
oea capabilities
oea --version
```

If `oea` is not installed, tell the user to run `python -m pip install -e .` in the repository (or `pip install .`). Do not claim commands exist that `oea capabilities` does not report.

## 0. Mandatory preflight — clarify before running any command

Before writing the task JSON or running `oea plan/discover/build/prepare` (and before any Gaussian submission), explicitly confirm the following with the user. Reuse facts the user already stated; do not re-ask answered items, and do not silently copy example values. If an item is missing, ask concise grouped questions and stop until it is clear.

1. **Monomer classes and pairing**: what type of monomer polymerizes with what type (e.g. dianhydride + diamine, diacid + diamine, dialdehyde + diamine, diisocyanate + diol, diacid + diol, or custom/declarative-template classes), which side is fixed/list/PubChem-searched, and the actual names/SMILES/CID/class queries. Confirm which side is role `a` and which is `b`, and that each role label matches the selected template (read [references/reaction-templates.md](references/reaction-templates.md)).
2. **Connection/capping mode**: ask whether the user specifies the connection/capping mode. If yes, follow it exactly (`connection_source: "user_specified"`). If not, ask whether the user has references; with references follow the literature workflow (`connection_source: "references"`). If neither, search the web for the relevant computational modeling conventions and have the agent author/select a declarative template, recording web evidence (`connection_source: "web_search"`). If evidence is conflicting/insufficient, ask the user. Only a role-unique built-in template may be used as `template_default`, clearly disclosed to the user. Never guess silently.
3. **Number of candidate molecules to build**: ask how many unique candidate molecules to build (`budget.max_candidates`); never guess or reuse example values. Also clarify the Gaussian submission budget (`budget.max_job_submissions`, concurrency/retries) separately from the build count. For active-learning sizes, if the user does not explicitly specify `screening.initial_samples` / `batch_size`, use `"auto"` (or omit them): after construction the engine derives them from the **actual ready candidate count N** — `initial_samples = N` when N = 10, otherwise `min(max(10, ceil(0.40*N)), N-1)` capped by `max_job_submissions`; `batch_size = max(1, min(10, ceil(0.10*N)))`. Report the effective values from `screening-report.json` / `prepare` output. If the actual candidate count is below 10, explain that active learning cannot train and ask the user to build more candidates.
4. **Calculation method**: ask whether the user specifies the computational protocol (method/functional, basis set, dispersion, solvation, optimization convergence/cycles). If yes, record it explicitly and follow it exactly. If not, ask for references and extract the protocol via `oea literature` with verified page citations. If neither user protocol nor references exist, propose web-searched computational evidence or the engine template defaults (e.g. B3LYP/Def2SVP, GD3BJ, SMD water) with explicit provenance and obtain the user's approval before using template defaults. Never use the test-only smoke-test protocol (HF/STO-3G + Loose + CalcFC) for real scientific tasks; the engine supports only neutral closed-shell singlet, single-segment optimization with `frequency=false`, and unsupported protocols must be reported.
5. **Execution environment** (before any Gaussian submission): local computer vs server, SSH/already_on_server, scheduler kind (`none`/PBS/Slurm), Gaussian executable/wrapper (`input_mode` for Windows 09W/16W), work/scratch dirs and resources. Run `oea doctor` before execution.

Record the confirmed answers in the task (`components`, `resolution.connection_source/evidence`, `budget`, `screening`, `quantum`, `execution`) and summarize them to the user before running.


## 1. Interpret the user's request

The user must state both reactive monomer classes and which class polymerizes/couples with which (not necessarily donor/acceptor pairs). Always confirm this in preflight item 1. Built-in class pairs (roles `a`/`b` = template `label`s):

- `dianhydride` + `diamine` → imidization (`dianhydride-diamine-imidization-v1`, legacy model `ab-nh-ch-capped-v1`; unused anhydride→N-H imide cap, unused diamine NH2 removed and adjacent C gets H; this C-H cap erases the second connection position, so o/m/p phenylenediamines collapse to one product);
- `diacid` + `diamine` → amide (`diacid-diamine-amide-v1`, terminal COOH/NH2 preserved);
- `dialdehyde` + `diamine` → imine (`dialdehyde-diamine-imine-v1`, terminal CHO/NH2 preserved);
- `diisocyanate` + `diol` → urethane (`diisocyanate-diol-urethane-v1`, terminal NCO/OH preserved);
- `diacid` + `diol` → ester (`diacid-diol-ester-v1`, terminal COOH/OH preserved).

For diamine roles, the built-in validation requires exactly two carbon-bound primary amine sites (`[N;X3;H2;+0]-[#6]`; amide/imide/sulfonamide nitrogens excluded). A dianhydride role requires exactly two applicable cyclic anhydride sites (5- or 6-membered rings). Other monomer classes require a declarative template whose `roles.a.label`/`roles.b.label` match the user's classes; author one via [references/reaction-templates.md](references/reaction-templates.md).

Each side may be fixed, a list, or searched: input modes `name`, `smiles`, `cid`, `class` (with optional `list` of items). `aromatic_primary_diamine` is only an optional search filter for diamine, not a global requirement.

Read [references/chemistry.md](references/chemistry.md) before selecting model topology or end groups. Do not invent database identifiers or claim a virtual product was retrieved online. A finite A-B model is not a proven synthesis or polymer repeat unit.

### Connection/capping resolution priority (mandatory)

1. **User specified** (`connection_source: "user_specified"`): if the user gives a connection/capping mode, template id, custom template file, model template or explicit override, follow it exactly; it overrides references and inference.
2. **References provided** (`connection_source: "references"`): run `oea literature <task.json> --output <run>/literature`, read page text/figures, confirm the reported linkage and capping/finite-model convention, then select the matching built-in template, author a template file, or write verified `explicit_overrides` with page citations. Put `kind:"literature"` evidence entries (`source_id`, `pdf_page`, `quote`, `note`) in `resolution.evidence`; `references` must be non-empty. If the reported connection is unsupported, say so explicitly.
3. **No specification and no references** (`connection_source: "web_search"`): search the web for computational modeling conventions of these monomer classes (linkage chemistry, end-group capping, finite-model definition), record `kind:"web"` evidence with `query`, `url`/`doi`, `quote`/`note`, `retrieved_at`, and save search notes if useful. If sources conflict or are insufficient, report that and ask the user; never invent a connection/capping rule. Only when no reliable information is found may a role-unique built-in template be used as `template_default` with explicit notice.
4. Record `resolution.connection_source`, `resolution.evidence` and explain the basis (user, page/URL or template default) in the reply. Do not hide that a rule came from a template default.

### Authoring a new declarative template

Read [references/reaction-templates.md](references/reaction-templates.md). Workflow: draft `templates/<template_id>.json` (schema_version `0.1`, roles `a`/`b` with `label`, `site_smarts`, `site_atoms`, `required_sites`, `constraints`, `coupling.operations`, `capping`, `formula_delta`, `validation_examples`) → `oea template validate templates/<id>.json` → iterate until valid → add `"template_files": ["templates/<id>.json"]` in the task, set component roles to the template labels, set `resolution.connection_source`/`evidence` → run preparation first and report assumptions before any Gaussian submission. Allowed operations are `bond`, `delete_atom`, `add_atom`, `set_hydrogens`, `add_hydrogens`; unknown fields/ops are rejected. Prefer `set_hydrogens` when prior bond-order changes affect implicit valence.

### Required: user-specified number of molecules to build

Before creating the task JSON, the agent MUST obtain from the user how many candidate molecules they want to build (the total number of unique candidate molecules after construction/deduplication), unless the user has already stated it. Do not silently reuse the numbers in `examples/` (such as 20 candidates or 50 submissions) as defaults. Ask one concise question when the count is missing.

- Record the user's requested build count as `budget.max_candidates`.
- Set `components.a.max_candidates` and `components.b.max_candidates` (per-side validated monomer caps) high enough to actually produce that many unique products. If one side is fixed, its cap can be 1 and the searched side cap should be at least the requested molecule count plus room for expected invalid/duplicate records; if both sides are searched, set both caps accordingly. After `oea build`, check `build-report.json` (`candidate_count`, `truncated`, `funnel`, `merged_duplicate_products`) and `build-rejections.json`; if fewer molecules were produced than requested, tell the user the actual number and reason (e.g. candidates exhausted, validation rejections, truncation) and show how auto active-learning sizes changed.
- `budget.max_candidates` (how many molecules to build) and `budget.max_job_submissions` (how many Gaussian job submissions are allowed, including retries) are separate. If the user says "compute N molecules", clarify whether N is the number of molecules to construct or the number of Gaussian submissions; never silently equate them.
- **Active-learning sizing for the generated candidate pool**: the user is asked for the build count, not necessarily the initial-training count. If the user does not decide `screening.initial_samples` / `batch_size`, leave them omitted or `"auto"`: `oea resolve` marks `initial_samples_policy`/`batch_size_policy = "auto_from_candidate_count"`, and `oea prepare` recomputes them from the **actual ready candidate count N** after build/geometry:
  - `initial_samples = N` when N = 10; otherwise `min(max(10, ceil(0.40*N)), N-1)`, capped by `budget.max_job_submissions`;
  - `batch_size = max(1, min(10, ceil(0.10*N)))`.
  The effective values are persisted in `state["screening_effective"]`, `screening-report.json`, `prepare` output, and `report.md`. Read and report them. If the user explicitly gives sizes, keep them (still >=10 and within budget/candidates). If the actual ready count is below 10, explain active learning cannot train and ask the user to build more candidates.

### Resolve connection/capping and method rules: manual or automatic

Read [references/resolution.md](references/resolution.md) when the user supplies references, asks for automatic decisions, or mixes explicit and inferred settings.

- **Connection/capping priority** (mandatory): user specification > supplied references > web search + agent-authored/selected declarative template > role-unique built-in template default (with explicit disclosure). Follow preflight item 2; never silently invent a connection or capping rule.
- If the user explicitly specifies the model/capping/connection, put those values in the task under `reaction_template`, `template_files`, `model` and/or `resolution.explicit_overrides` (for example `model.template: "ab-nh-ch-capped-v1"`). Explicit user choices take precedence.
- If the user asks for automatic determination without references, search the web for relevant computational modeling conventions, record `web` evidence, and author/select a declarative template validated by `oea template validate`; use `resolution.mode: "auto"` or `"hybrid"`. The engine may infer a unique template by role labels and explicit SMILES and records origins in `resolution-report.json`; it never invents an unvalidated template.
- **Calculation-method priority**: explicit user protocol > verified reference protocol > web-searched/user-approved protocol or explicitly approved template defaults. Ask preflight item 4; do not assume B3LYP/Def2SVP or any default, and never use the test-only HF/STO-3G smoke protocol for real tasks. If the user does not specify and there are no references, propose concrete settings (with web/template provenance) and get approval; record `resolution.evidence` and `resolution-report.json` origins.
- For `manual` mode, require the rules explicitly (or `allow_template_defaults: true` only for declared template defaults). Missing chemistry fields must error rather than be guessed.

### 2. Literature references

If the user supplies papers/SI:

1. Put each file path relative to the task JSON in `references` (`kind: "file"`, `role: "main_text"` or `"supporting_information"`, optional `parent_id`), or record DOI/URL (`kind: "doi"`/`"url"`). A DOI/URL alone only records that full text is required; do not claim you read it.
2. Run `oea literature <task.json> --output <run>/literature`. It writes page-by-page text files and `method-evidence.json` containing candidate values, PDF page numbers, excerpts, `requires_context_review` status and `potential_conflicts`.
3. **Read the extracted page text yourself** (and figures if the user provides accessible pages/images). Confirm which values actually describe the computational protocol and finite model; do not trust regex matches blindly (e.g. "water" may only be experimental solvent).
4. Fill resolved values into the task JSON as `resolution.mode: "literature"` or `"hybrid"` plus `resolution.explicit_overrides` (field paths such as `quantum.method`, `quantum.basis`, `quantum.dispersion`, `quantum.solvation`, `model.template`), and record the evidence/citation in your explanation to the user. Leave unreported values unresolved; if `allow_template_defaults` is used, call the result "based on literature with template-filled parameters", never "exact reproduction".
5. Optional machine resources (cores, memory, queue) come from the environment configuration, not from the paper.

The engine only supports single-segment optimization-only Gaussian protocols with `charge=0`, `multiplicity=1`, `frequency=false`. Do not map a paper's two-stage (optimize then single-point) or TD-DFT optical gap protocol onto this engine and claim reproduction.

### 3. Write or check the task JSON

Read [references/contracts.md](references/contracts.md). Use `schema_version: "0.2"`. Examples: `examples/minimal-auto.json` (short input, automatic rules), `examples/ntcda-diamines.json`, `examples/fixed-diamine.json`, `examples/multiple-monomers.json`.

Key fields:

- `components.a` and `components.b`: `role` must equal the selected template's `roles.a.label` / `roles.b.label` (e.g. `diacid`/`diamine`, `dianhydride`/`diamine`); `input` (`mode` + `value`, or `list` + `items`) and positive `max_candidates` (per-side caps derived from the user-requested build count).
- `model`: optional in auto/hybrid or with `allow_template_defaults: true`; `template` must equal the selected template's `model_id` (legacy `ab-nh-ch-capped-v1`, or `ab-amide-open-v1`, `ab-imine-open-v1`, `ab-urethane-open-v1`, `ab-ester-open-v1`), `stereochemistry: "preserve_and_flag_unspecified"`, `max_products_per_pair`, `num_conformers`, `seed`.
- `quantum`: `method`, `basis`, `dispersion`, `solvation` (`{"model": "SMD"|"PCM", "solvent": "..."}` or null), `charge: 0`, `multiplicity: 1`, `optimization_max_cycles`, optional `optimization_convergence` (`default`/`loose`/`tight`) and `optimization_hessian` (`default`/`initial`), `frequency: false`. Use literature/user-specified protocol for real tasks; test-only simple protocols are for smoke tests only.
- `budget`: `max_candidates` is the **user-requested total number of unique candidate molecules to build** (required; never copy the example value without user confirmation), plus `max_job_submissions`, `max_concurrent_jobs`, `max_retries_per_molecule`. Retries count toward submissions.
- `screening`: `mode: "active_learning"`, sizes (`initial_samples`, `batch_size`, `max_rounds`), objective/acquisition/branch policy as in examples, optional `algorithms`. Omit `initial_samples`/`batch_size` (or set `"auto"`) to derive them from the actual ready candidate count after build; explicit values are respected. Omit `algorithms` for the default four; a non-empty list runs only those algorithms. Empty/duplicate/unknown lists are rejected. `initial_samples` must be >= 10 and fit budget/candidates.
- `resolution`: `mode` (`manual`/`auto`/`literature`/`hybrid`), `allow_template_defaults`, `explicit_overrides`, `on_ambiguity: "record_alternatives_and_ask"`, `connection_source` (`user_specified`/`references`/`web_search`/`template_default`), `evidence` (list of `{kind: user|literature|web, ...}`).
- `template_files`: optional list of template JSON paths relative to the task file for custom reaction templates.
- `execution`: `mode: "prepare_only"` until the user explicitly authorizes computation; then `"execute"` together with `--execute`.
- `references`: list, may be empty.

Before writing the task JSON, complete preflight items 1–4 (monomer classes/pairing, connection/capping source, candidate count + active-learning sizing, calculation method) and confirm them with the user; before Gaussian submission complete item 5 (execution environment). Do not start `oea plan/discover/build/prepare` while items 1–4 are unresolved; do not start computational execution before item 5 is resolved.

## 4. Environment: ask before executing Gaussian

Read [references/compute-environment.md](references/compute-environment.md). Before any Gaussian submission, the user must choose their own computer (`local_computer`) or a server (`remote_server`), and for a server specify connection method (`ssh` or `already_on_server`) separately from scheduler (`none`, `pbs`, `slurm`). Do not infer local execution or permission to run on a login node.

Copy the matching template from `configs/environments/` to a user-specific file, fill `configured: true`, Gaussian executable **or** wrapper (exactly one), `work_dir`, `scratch_dir`, resources, and connection/scheduler fields. Never store passwords, private key contents or passphrases. Then run:

```bash
oea doctor --environment path/to/environment.json
```

Reuse a previously configured/authorized environment if the user points to one. Report missing fields rather than guessing.

## 5. Run the pipeline

Preparation (safe, no network if inputs are SMILES/lists; PubChem names/classes need network):

```bash
oea plan task.json --output runs/name
oea discover --run runs/name      # PubChem/user input -> monomers.json + provenance/rejections
oea build --run runs/name         # A-B model construction -> candidates.json + attachment maps
oea prepare --run runs/name       # conformers + .gjf + initial diverse set
oea report --run runs/name
```

Or `oea run task.json --output runs/name` (prepares only unless `--execute` is supplied and task mode is `execute`).

Inspect `discovery-report.json`, `build-report.json`, `geometry-report.json`, rejection files and `resolution-report.json`. Report template id, connection source/evidence, truncation, rejected monomers/products, funnel statistics (`funnel`), merged duplicate products (`merged_duplicate_products`: distinct parent pairs collapsing to one unique structure — sample counts must be unique structures) and origin of inferred fields. If discovery fails due to network, report it as failed/deferred, not an empty successful search.

When PubChem database results contain more valid monomers than the requested build count, the engine does not simply take the first records: it selects a diverse subset covering distinct Murcko scaffolds and maximizing fingerprint dissimilarity (max-min Tanimoto), and records molecule/scaffold counts under `discovery-report.json["diversity"]`. User-supplied SMILES lists keep their given order. Report the scaffold coverage and any truncation to the user so they know what types were covered.

Execution (only after the user authorizes and environment passes `doctor`):

```bash
oea run task.json --output runs/name --environment env.json --execute
oea watch --run runs/name --environment env.json --execute --poll-seconds 300 --max-hours 72
```

`watch` repeats collect/restart/submit/advance/report until `complete` or deadline. Manual step control is also available: `oea submit --run ... --environment ... --execute`, `oea collect --run ...`, `oea advance --run ...`, `oea restart --run ... --execute`, `oea reconcile --run ... --id <id> --scheduler-id <jobid>`, `oea report --run ...`. Also: `oea templates` lists built-in templates and `oea template validate file.json` validates a custom template. Changing only `execution.mode` (prepare_only → execute) can reuse the same run directory: re-run `oea plan`/`oea run` with the updated task; the manifest records `authorization_history`. Other task changes still require a new directory.

Execution safety rules:

- `execution.mode` must be `execute` and CLI must include `--execute` for submission/restart.
- Never put molecule names/SMILES/literature text into shell commands; the engine uses fixed templates and argument arrays.
- If submission outcome is unknown (`submission_unknown`, timeout/connection loss), reconcile before retrying; repeated attempts count toward budget. For direct/local execution, unknown outcomes require manual inspection.
- Do not repeatedly ask approval for already authorized jobs; stay within the configured budget.

## 6. Active learning and results

Read [references/active-learning.md](references/active-learning.md). After construction, the default workflow is active learning:

- Common baseline: farthest-first diverse initial set, computed first. When `screening.initial_samples`/`batch_size` are `"auto"` (default when omitted), `prepare` derives them from the actual ready candidate count N: initial = N if N = 10 else `min(max(10, ceil(0.40*N)), N-1)` capped by `max_job_submissions`; batch = `max(1, min(10, ceil(0.10*N)))`. Effective values are written to `screening-report.json`, state and `report.md`; report them to the user.
- Four independent branches unless user selected algorithms; each branch trains on common baseline + its own accepted acquisitions, ranks unlabeled candidates by lowest predicted gap, selects `batch_size`; DFT computations are shared/deduplicated across branches.
- Grouped cross-validation by monomer scaffold; minimum 10 accepted labels and 2 groups. Terminal failed attempts are excluded from pending/training and recorded, not silently deleted. If terminal failures reduce the common initial set below `initial_samples`, `advance` deterministically replenishes it from unused ready candidates and records `baseline_history`.
- `screening.failure_policy` defaults to `global_shared_infeasible`: branches share deduplicated DFT attempts and the global terminal-failure set while keeping branch-local predictions/training labels. Report both branch logical queries and global unique/retried attempts from `round-comparison.json`/`report.md`; state this condition when comparing algorithms.
- Metrics/predictions/training labels saved per branch/round; final predictions saved under `branches/<algorithm>/final/`. `round-comparison.json` and `report.md` include selected IDs/predicted gaps per round, effective sizes, and branch/global cost.

Report results with [references/contracts.md](references/contracts.md) caveats:

- Only accepted, protocol-compatible calculations provide DFT labels. Keep predicted and measured gaps separate (`labels.csv` vs `predictions.json` / `round-comparison.json`).
- Without frequency verification, `minimum_verified=false`; do not call the geometry a verified minimum.
- A finite-model orbital gap is not a polymer band gap, conductivity measurement, or proof of electrode performance.
- State which stages actually ran and which are blocked/unsupported. Deliver the resolved task, candidate/source records, model structures, calculation settings, status/rejection summary, and measured vs predicted rankings.

## 7. Environment/template reference

Example environment templates live in `configs/environments/`:

- `local-computer.json`
- `ssh-pbs-server.json`
- `ssh-slurm-server.json`
- `onsite-slurm-server.json`

All are `configured: false`; they are templates only and cannot execute until filled and validated.

- Literature extraction absence status is `not_detected_in_extracted_text` with `absence_verified: false`; never present "not found in extracted text" as proof the paper did not report it. Regex extraction remains a clue for context review.
- Do not claim simulated executor tests prove real Gaussian/PBS/Slurm end-to-end execution; report such runs explicitly as simulation.
- Changing only `execution.mode` can reuse the same run directory after re-running `oea plan`/`oea run`; the manifest records `authorization_history`.
- More references: [reaction-templates.md](references/reaction-templates.md), [chemistry.md](references/chemistry.md), [contracts.md](references/contracts.md), [resolution.md](references/resolution.md), [active-learning.md](references/active-learning.md).
