---
name: organic-electrode-design
description: Design organic-electrode candidates from two reactive monomer classes (dianhydride + diamine) using user-defined rules, template inference or supplied literature. Search PubChem, build capped finite A-B models, prepare and run Gaussian HOMO-LUMO gap calculations on local or remote environments, and screen low-gap candidates with four-branch active learning.
---

# Organic electrode design

## What this skill drives

This skill drives the `organic-electrode-agent` engine (`oea` CLI, Python package `organic_electrode`). The engine implements:

- PubChem discovery by name, SMILES, CID or class query, with provenance, caching and truncation flags.
- A-B imide model construction with validated `ab-nh-ch-capped-v1` capping, site enumeration, atom mapping and element balance checks.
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

## 1. Interpret the user's request

Treat the two components as reactive monomer classes, not necessarily donor/acceptor pairs:

- `a`: dianhydride (exactly two applicable cyclic anhydride sites; 5- or 6-membered anhydride rings).
- `b`: diamine (exactly two carbon-bound primary amine sites; amide/imide/sulfonamide nitrogens excluded).

Each side may be fixed, a list, or searched: input modes `name`, `smiles`, `cid`, `class` (with optional `list` of items). `aromatic_primary_diamine` is only an optional search filter for diamine, not a global requirement.

Read [references/chemistry.md](references/chemistry.md) before selecting model topology or end groups. Ask only when ambiguity changes chemical identity, connectivity or requested scope. Reuse the user's existing protocol, resource configuration and authorization. Do not invent database identifiers or claim a virtual product was retrieved online.

The validated model is `ab-nh-ch-capped-v1`: one dianhydride A plus one diamine B; the unused dianhydride anhydride site becomes an N-H imide cap (replace bridge O by NH); the unused diamine terminal -NH2 is removed and the attached carbon gets H. Do not replace the terminal nitrogen by carbon. This is a computational finite model, not a proven synthesis or polymer repeat unit. Other reaction/capping templates are not implemented and must be reported as unsupported.

### Required: user-specified number of molecules to build

Before creating the task JSON, the agent MUST obtain from the user how many candidate molecules they want to build (the total number of unique candidate molecules after construction/deduplication), unless the user has already stated it. Do not silently reuse the numbers in `examples/` (such as 20 candidates or 50 submissions) as defaults. Ask one concise question when the count is missing.

- Record the user's requested build count as `budget.max_candidates`.
- Set `components.a.max_candidates` and `components.b.max_candidates` (per-side validated monomer caps) high enough to actually produce that many unique products. If one side is fixed, its cap can be 1 and the searched side cap should be at least the requested molecule count plus room for expected invalid/duplicate records; if both sides are searched, set both caps accordingly. After `oea build`, check `build-report.json` (`candidate_count`, `truncated`) and `build-rejections.json`; if fewer molecules were produced than requested, tell the user the actual number and reason (e.g. candidates exhausted, validation rejections, truncation).
- `budget.max_candidates` (how many molecules to build) and `budget.max_job_submissions` (how many Gaussian job submissions are allowed, including retries) are separate. If the user says "compute N molecules", clarify whether N is the number of molecules to construct or the number of Gaussian submissions; never silently equate them.
- `screening.initial_samples` must be >= 10 and must not exceed the build count or submission budget; if the requested build count is below 10, explain that active learning cannot train and ask how to proceed.

### Resolve connection/capping rules: manual or automatic

Read [references/resolution.md](references/resolution.md) when the user supplies references, asks for automatic decisions, or mixes explicit and inferred settings.

- If the user explicitly specifies the model/capping/connection, put those values in the task under `model` and/or `resolution.explicit_overrides` (for example `model.template: "ab-nh-ch-capped-v1"`). Explicit user choices take precedence.
- If the user asks for automatic determination, use `resolution.mode: "auto"` or `"hybrid"`. Within the only validated template, the engine infers `dianhydride-diamine-imidization-v1` and `model.template: "ab-nh-ch-capped-v1"`, records those origins in `resolution-report.json`, and enumerates all non-equivalent site combinations. It never invents an unvalidated template.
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

- `components.a` (`role: "dianhydride"`) and `components.b` (`role: "diamine"`): `input` (`mode` + `value`, or `list` + `items`) and positive `max_candidates` (per-side caps derived from the user-requested build count).
- `model`: optional in auto/hybrid or with `allow_template_defaults: true`; explicit template `ab-nh-ch-capped-v1`, `stereochemistry: "preserve_and_flag_unspecified"`, `max_products_per_pair`, `num_conformers`, `seed`.
- `quantum`: `method`, `basis`, `dispersion`, `solvation` (`{"model": "SMD"|"PCM", "solvent": "..."}` or null), `charge: 0`, `multiplicity: 1`, `optimization_max_cycles`, `frequency: false`.
- `budget`: `max_candidates` is the **user-requested total number of unique candidate molecules to build** (required; never copy the example value without user confirmation), plus `max_job_submissions`, `max_concurrent_jobs`, `max_retries_per_molecule`. Retries count toward submissions.
- `screening`: `mode: "active_learning"`, sizes (`initial_samples`, `batch_size`, `max_rounds`), objective/acquisition/branch policy as in examples, optional `algorithms`. Omit `algorithms` for the default four; a non-empty list runs only those algorithms. Empty/duplicate/unknown lists are rejected. `initial_samples` >= 10 and must fit budget/candidates.
- `resolution`: `mode` (`manual`/`auto`/`literature`/`hybrid`), `allow_template_defaults`, `explicit_overrides`, `on_ambiguity: "record_alternatives_and_ask"`.
- `execution`: `mode: "prepare_only"` until the user explicitly authorizes computation; then `"execute"` together with `--execute`.
- `references`: list, may be empty.

Before writing the task JSON, confirm the user's requested number of molecules to build; then ask only for other decisions that change the result (e.g. which monomer is fixed, actual computation target/connection, submission budget, whether defaults may fill unspecified protocol fields). Do not block chemistry preparation on unresolved execution settings.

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

Inspect `discovery-report.json`, `build-report.json`, `geometry-report.json`, rejection files and `resolution-report.json`. Report truncation, rejected monomers/products, and origin of inferred fields. If discovery fails due to network, report it as failed/deferred, not an empty successful search.

When PubChem database results contain more valid monomers than the requested build count, the engine does not simply take the first records: it selects a diverse subset covering distinct Murcko scaffolds and maximizing fingerprint dissimilarity (max-min Tanimoto), and records molecule/scaffold counts under `discovery-report.json["diversity"]`. User-supplied SMILES lists keep their given order. Report the scaffold coverage and any truncation to the user so they know what types were covered.

Execution (only after the user authorizes and environment passes `doctor`):

```bash
oea run task.json --output runs/name --environment env.json --execute
oea watch --run runs/name --environment env.json --execute --poll-seconds 300 --max-hours 72
```

`watch` repeats collect/restart/submit/advance/report until `complete` or deadline. Manual step control is also available: `oea submit --run ... --environment ... --execute`, `oea collect --run ...`, `oea advance --run ...`, `oea restart --run ... --execute`, `oea reconcile --run ... --id <id> --scheduler-id <jobid>`, `oea report --run ...`.

Execution safety rules:

- `execution.mode` must be `execute` and CLI must include `--execute` for submission/restart.
- Never put molecule names/SMILES/literature text into shell commands; the engine uses fixed templates and argument arrays.
- If submission outcome is unknown (`submission_unknown`, timeout/connection loss), reconcile before retrying; repeated attempts count toward budget. For direct/local execution, unknown outcomes require manual inspection.
- Do not repeatedly ask approval for already authorized jobs; stay within the configured budget.

## 6. Active learning and results

Read [references/active-learning.md](references/active-learning.md). After construction, the default workflow is active learning:

- Common baseline: farthest-first diverse initial set, computed first.
- Four independent branches unless user selected algorithms; each branch trains on common baseline + its own accepted acquisitions, ranks unlabeled candidates by lowest predicted gap, selects `batch_size`; DFT computations are shared/deduplicated across branches.
- Grouped cross-validation by monomer scaffold; minimum 10 accepted labels and 2 groups. Terminal failed attempts are excluded from pending/training and recorded, not silently deleted.
- Metrics/predictions/training labels saved per branch/round; final predictions saved under `branches/<algorithm>/final/`.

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
