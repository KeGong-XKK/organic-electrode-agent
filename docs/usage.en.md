# Detailed Usage Guide (English)

[简体中文](usage.md) | **English**

This guide walks through installation, real Gaussian calculation, literature parsing and active learning. For a quick start, see the root [README.en.md](../README.en.md).

## 1. Workflow Overview

```text
Your input: dianhydride A + diamine B (name / SMILES / CID / class query / list)
   ↓ oea discover   PubChem online search + local functional-group validation
   ↓ oea build      enumerate attachment sites, build capped A–B finite model
   ↓ oea prepare    ETKDG conformers + MMFF pre-optimization + Gaussian .gjf
   ↓ oea submit/collect/watch  run Gaussian, validate logs, get HOMO–LUMO gap
   ↓ active learning  default Ridge / Tanimoto-KRR / Random Forest / Extra Trees branches
Output: labels.csv, report.md, round-comparison.json, per-round predictions/metrics under branches/
```

Only one validated model template is supported: `ab-nh-ch-capped-v1` (A–B linkage, N–H cap on the dianhydride side, C–H cap on the diamine side). Only neutral closed-shell singlets and single-segment geometry optimization are supported.

## 2. Installation

Requires Python 3.10+:

```bash
git clone git@github.com:KeGong-XKK/organic-electrode-agent.git
cd organic-electrode-agent
python -m pip install -e .
oea capabilities          # list implemented backends and algorithms
python -m pip install -e ".[test]" && pytest -q   # optional: run tests
```

Gaussian is not required for discovery, construction and preparation; to run real calculations, install Gaussian yourself and fill an environment configuration.

## 3. Writing a Task JSON

The easiest way is to copy `examples/minimal-auto.json`, which explicitly specifies only the two monomers and lets everything else be resolved automatically. Edit only `components.a` and `components.b`:

```json
{
  "schema_version": "0.2",
  "name": "My screening task",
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

Notes:

- **The user must explicitly specify how many molecules to build**: `budget.max_candidates` is the total number of unique candidate molecules after construction/deduplication; there is no implicit default. The `20` in the JSON above is only an example. `components.a.max_candidates` / `components.b.max_candidates` are per-side discovery/validation caps and must be large enough to produce the target count (set a fixed side to 1). After building, check `candidate_count` and `truncated` in `build-report.json`; if fewer molecules were produced than requested, report the shortfall and reason honestly. If the user has not stated a number in the conversation, the agent must ask before writing the task.
- `budget.max_candidates` (how many molecules to build) and `budget.max_job_submissions` (how many Gaussian submissions are allowed, including retries) are separate; clarify when the user says "compute N molecules" is ambiguous.
- Input `mode`: `smiles`, `name` (PubChem name lookup), `cid` (PubChem CID), `class` (`aromatic_primary_diamine` / `primary_diamine` / `cyclic_dianhydride`), or `list` mixing multiple entries.
- `resolution.mode`: `manual` / `auto` / `literature` / `hybrid`. `auto`/`hybrid` selects the only validated template and records its origin; explicit `model.template` or `explicit_overrides` takes precedence.
- Omit `screening.algorithms` to use all four default algorithms; an explicit non-empty list runs only the selected ones.
- Gaussian submission requires **both** `execution.mode=execute` in the task and `--execute` on the command line.
- Budget: `max_candidates` target number of candidate molecules to build, `max_job_submissions` total submissions including retries, `max_concurrent_jobs` concurrency, `max_retries_per_molecule` per-molecule retries. `initial_samples` must be >= 10 and must not exceed the build count or submission budget; if the requested build count is below 10, explain that active learning cannot train.

Full field contract: [contracts.md](../skills/organic-electrode-design/references/contracts.md). More examples are in `examples/`.

## 4. Preparation Commands

```bash
oea capabilities
oea plan examples/minimal-auto.json --output runs/demo
oea discover --run runs/demo
oea build --run runs/demo
oea prepare --run runs/demo
oea report --run runs/demo
```

Or complete preparation in one command:

```bash
oea run examples/minimal-auto.json --output runs/demo
```

Check the results:

- `runs/demo/resolution-report.json`: which fields were user-specified, auto-inferred or template defaults.
- `runs/demo/discovery-report.json` / `discovery-rejections.json`: counts, truncation flags and rejected structures; the `diversity` field records selected molecule count and covered scaffold count per side. When PubChem database results exceed the candidate cap, the engine first covers distinct Murcko scaffolds and then fills remaining slots by max-min Tanimoto distance on Morgan fingerprints (farthest-point sampling), instead of taking only the first PubChem records; user-supplied SMILES lists keep their given order.
- `runs/demo/build-report.json` / `build-rejections.json`: candidate counts, groups and failure reasons.
- `runs/demo/geometry-report.json`: conformer generation success/failure.
- `runs/demo/initial-selection.json`: diverse initial set.

Offline check of examples, environments and documentation links:

```bash
python scripts/validate_design.py
```

## 5. Using Reference Papers

If you use an agent, put the paper files near the task file and say:

> I have reference files: main text `references/paper.pdf` and SI `references/si.pdf`. First read the paper to determine the calculation method and model, then compute the 50 candidate molecules I want to build.

The agent performs the extraction below, reviews page numbers/excerpts, writes confirmed settings into `explicit_overrides` with justification. You can also run the steps yourself.

A runnable demo is included (`examples/literature-example.json` references `examples/references/sample-method.txt`; its text is synthetic demonstration text, not a real paper):

```bash
oea literature examples/literature-example.json --output runs/lit-demo
```

To use a real paper:

1. Add local relative paths (main text/SI) or DOI/URL entries to `references` in the task JSON:

```json
"references": [
  {"id": "paper-1", "kind": "file", "path": "references/paper.pdf", "role": "main_text"},
  {"id": "si-1", "kind": "file", "path": "references/si.pdf", "role": "supporting_information", "parent_id": "paper-1"}
]
```

2. Extract page-level text and candidate evidence:

```bash
oea literature path/to/task.json --output runs/demo-literature
```

3. Read the page `.txt` files and `method-evidence.json` under `runs/demo-literature/`. Each evidence entry has a field, candidate value, PDF page, nearby figure/table locator, excerpt and `requires_context_review` status; conflicts are listed in `potential_conflicts`, unreported fields as `not_reported`.

4. After review, fill `resolution.mode` (`literature` or `hybrid`) and `resolution.explicit_overrides` in the task JSON, e.g.:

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

Regex matches are leads, not conclusions. Optical gaps, TD-DFT excitation energies, two-stage optimize+single-point protocols, periodic models or open-shell protocols cannot be treated as the current single-segment optimization protocol. Missing fields remain unresolved; when template defaults are used, describe the result as "based on literature with template-filled parameters", not exact reproduction. See [resolution.md](../skills/organic-electrode-design/references/resolution.md).

## 6. Gaussian Compute Environment

Copy a template and set `configured: true`:

```bash
cp configs/environments/local-computer.json my-local-env.json
```

Minimum fields:

- `gaussian.executable` **or** `gaussian.wrapper` (exactly one): Gaussian executable, or a wrapper reading `.gjf` from stdin and writing the log to stdout.
- `work_dir`, `scratch_dir`: writable directories.
- `resources.cores`, `resources.memory_gb`: cores and memory per job.
- `configured: true`.

Pre-check:

```bash
oea doctor --environment my-local-env.json
```

Four target/connection scenarios:

| Scenario | `target` | `connection.method` | `scheduler.kind` |
| --- | --- | --- | --- |
| Own computer | `local_computer` | `local` | `none` |
| SSH server + PBS | `remote_server` | `ssh` | `pbs` |
| SSH server + Slurm | `remote_server` | `ssh` | `slurm` |
| Already on server | `remote_server` | `already_on_server` | `none` / `pbs` / `slurm` |

SSH also requires `host_alias` (or `host`+`user`), `authentication` (only `ssh_config` or `agent`) and `host_key_policy: "strict"`. **Never store passwords or private-key contents.** Scheduler fields: PBS `queue/account/walltime`; Slurm `partition/account/walltime`. Files are transferred via SSH stdin/stdout. See [compute-environment.md](../skills/organic-electrode-design/references/compute-environment.md).

Templates in `configs/environments/`: `local-computer.json`, `ssh-pbs-server.json`, `ssh-slurm-server.json`, `onsite-slurm-server.json`.

## 7. Running Calculations and Active Learning

Change the task JSON `execution.mode` from `prepare_only` to `execute`, then run:

```bash
oea run path/to/task.json --output runs/demo --environment my-local-env.json --execute
# Multi-round active-learning loop: submit/collect/select until complete or deadline
oea watch --run runs/demo --environment my-local-env.json --execute --poll-seconds 300 --max-hours 72
```

Step-by-step control is also available:

```bash
oea submit  --run runs/demo --environment my-local-env.json --execute
oea collect --run runs/demo
oea advance --run runs/demo
oea restart --run runs/demo --execute
oea reconcile --run runs/demo --id <candidate_id> --scheduler-id <jobid>
oea report  --run runs/demo
```

Active-learning rules:

- Omitting `screening.algorithms` uses four algorithms: `ridge`, `tanimoto_krr`, `random_forest`, `extra_trees`; an explicit non-empty list runs only those selected.
- Without historical labels, a common initial set is selected by farthest-point sampling on full-molecule fingerprints; training requires at least 10 accepted labels and 2 scaffold groups.
- Branches select independently; each branch trains on common baseline labels + its own accepted selections, while protocol-compatible DFT results are shared and deduplicated.
- Budget counts deduplicated submission attempts including retries. Unknown submission outcome (`submission_unknown`) requires scheduler reconciliation first. Terminal failures do not block later rounds and appear in reports.
- For optimization step limit (`opt_step_limit`) with retries remaining, `restart` continues from the last verified geometry; repeating an old geometry is rejected.

See [active-learning.md](../skills/organic-electrode-design/references/active-learning.md).

## 8. Run Directory Outputs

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

`report.md` contains the accepted DFT gap ranking and rejected attempts; `round-comparison.json` summarizes per-algorithm per-round selections/accepted counts/prediction error/lowest gap; `labels.csv` contains accepted labels only. Predicted and measured results are always stored separately.

## 9. Using as an Agent / Skill

1. Install the engine and make sure `oea` is on PATH.
2. Copy the whole `skills/organic-electrode-design/` directory into your agent's skills directory (for Claude Code, e.g. `~/.claude/skills/organic-electrode-design/` or project `.claude/skills/`; follow the convention of other platforms).
3. Tell the agent the monomers and goal in natural language; you must include **how many candidate molecules to build**, for example:

> Use NTCDA and aromatic diamines to design low HOMO–LUMO gap organic-electrode candidates; search PubChem and build 50 candidate molecules; compute on my computer first (environment file `my-local-env.json`) with at most 50 submissions.

If the count is not given, the agent asks "how many candidate molecules do you want to build?" (stored in `budget.max_candidates`) and never silently reuses the 20/50 numbers from examples. The agent then confirms monomer roles, capping/connection rules (manual or automatic), references and compute environment, creates/checks the task JSON, calls `oea` for discovery, construction, preparation, calculation and active learning, and explains reports. Full operational rules: [SKILL.md](../skills/organic-electrode-design/SKILL.md).

## 10. Scientific Limitations and FAQ

- A finite-model orbital gap is not a polymer band gap, conductivity or electrode performance; products are virtual enumerated structures (`virtual_unverified`), not proven synthesis.
- Without frequency calculations `minimum_verified=false`; do not claim a verified imaginary-frequency-free minimum.
- Only one validated template `ab-nh-ch-capped-v1` exists; new linkages/end groups need independent definition and validation.
- Real Gaussian 16/09 end-to-end calculations are not part of automated tests; `oea doctor` only checks configuration and command availability and does not replace a small trial calculation.
- PubChem name/class searches require network; reaching a cap sets `truncated=true`; network failures are recorded as failures, not empty successful searches.
- Literature extraction relies on text regex; scanned PDFs or structure figures need OCR/visual review.

More docs: [Architecture](architecture.md), [Portability](portability.md), [Validation and tests](validation.md), [Readiness report](../reports/READINESS.md).
