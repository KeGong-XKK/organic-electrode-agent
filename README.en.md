# Organic Electrode Agent

[简体中文](README.md) | **English**

GitHub repository: <https://github.com/KeGong-XKK/organic-electrode-agent>

Design organic-electrode candidate molecules from two reactive monomer classes: dianhydride (A) and diamine (B). The project searches and validates monomers, enumerates A–B connections and caps, builds finite molecular models and 3D conformers, runs Gaussian HOMO–LUMO gap calculations, and screens low-gap candidates with active learning.

The repository provides:

- A standalone Python engine and `oea` CLI (`src/organic_electrode/`).
- An AI-agent Skill: `skills/organic-electrode-design/`.
- Task/environment examples, an offline design-check script, and tests.

> **Current scope (honest status)**: chemistry construction, PubChem discovery, Gaussian input/log parsing, local/SSH/PBS/Slurm execution adapters and four-algorithm active learning are implemented and covered by simulated end-to-end tests. **No** real Gaussian 16/09 end-to-end calculation has been validated inside this repository yet; before real calculations, run `oea doctor` in your environment and validate with a small sample. Literature reading extracts page-level text and evidence; final protocol decisions must be reviewed by the agent/user and are not claimed to be automatic exact reproduction.

## Core Features

| Need | Implementation |
| --- | --- |
| Name two monomer classes and search candidates online automatically | `oea discover` calls PubChem PUG REST: name, SMILES, CID and class queries (aromatic primary diamine, primary diamine, cyclic dianhydride). Class queries use SMARTS pre-filtering followed by strict local functional-group validation; raw responses, source URLs, query parameters, cache and truncation flags are saved |
| Build molecules automatically | `oea build` enumerates two anhydride sites × two primary amine sites, caps unused sides with `ab-nh-ch-capped-v1` (N–H imide on the dianhydride side, C–H on the diamine side), and checks element balance, single connectivity, charge/radicals, atom mapping and deduplication |
| 3D conformers and Gaussian input | `oea prepare` uses ETKDGv3 multi-conformer embedding + MMFF94s pre-optimization to choose the lowest-force-field-energy conformer and writes `.mol` / `.gjf` files |
| Manual or automatic connection/capping rules | `resolution.mode` supports `manual` / `auto` / `literature` / `hybrid`. Explicit `model.template` takes precedence; `auto`/`hybrid` selects the only currently validated template and records its origin; unsupported templates are rejected explicitly |
| Determine methods from references | `oea literature` extracts page-level text from PDF/TXT/MD and writes `method-evidence.json` (candidate functional/basis/dispersion/solvent/optimization/frequency/charge/multiplicity/software values with page numbers, excerpts and conflicts); the agent reviews them and fills `explicit_overrides` in the task |
| Choose where/how Gaussian runs | Environment configuration is separate from material tasks: local computer `local`; server `ssh` or `already_on_server`; scheduler `none` / `pbs` / `slurm`. `oea doctor` pre-checks executables, directories and scheduler commands |
| Screen low-gap molecules with active learning | Diverse initial set → Gaussian labels → four default algorithms (Ridge, Tanimoto KRR, Random Forest, Extra Trees) with independent training/selection and shared DFT → grouped cross-validation → ranking report. Explicitly selected algorithms replace the default |
| Resumable and auditable | SQLite state, coordinator lock, per-run submission budget, `submission_unknown` requires reconciliation before retry, optimization step-limit geometry recovery/retry, rejection reasons, predicted vs measured results kept separate |

A finite-model orbital gap **must not** be treated as a polymer band gap, conductivity or electrode performance; without frequency calculations `minimum_verified=false`.

## Installation

Requires Python 3.10+. Main dependencies: RDKit, NumPy, SciPy, scikit-learn, threadpoolctl, pypdf.

```bash
# In the repository root
python -m pip install -e .
# or install as a normal package
python -m pip install .

# Run tests (requires pytest)
python -m pip install -e ".[test]"
pytest -q
```

Gaussian must be installed and configured by the user; this repository does not include Gaussian. PubChem name/class discovery needs network access; structure construction and simulated tests run offline.

## Quick Start (prepare only, no calculation submission)

```bash
oea capabilities
oea plan examples/minimal-auto.json --output runs/demo
oea discover --run runs/demo
oea build --run runs/demo
oea prepare --run runs/demo
oea report --run runs/demo
```

Or complete the preparation stages in one command:

```bash
oea run examples/minimal-auto.json --output runs/demo
```

`examples/minimal-auto.json` explicitly specifies only two monomer classes (PMDA plus a list of diamines). `auto` resolution selects the reaction/capping templates (`dianhydride-diamine-imidization-v1` / `ab-nh-ch-capped-v1`), fills template defaults for the calculation protocol, and records their origins in `resolution-report.json`.

Other examples:

- `examples/ntcda-diamines.json`: NTCDA + PubChem aromatic primary diamine class search.
- `examples/fixed-diamine.json`: fixed p-phenylenediamine, search cyclic dianhydrides.
- `examples/multiple-monomers.json`: multiple dianhydrides × multiple diamines.
- `examples/drafts/literature-driven.json`: draft waiting for literature review to fill protocol fields.
- `configs/environments/`: templates for local computer, SSH+PBS, SSH+Slurm and already-on-server Slurm.

Offline check of example/config files and documentation links:

```bash
python scripts/validate_design.py
```

## Using Real Reference Files

1. Add local relative paths (main text/SI) or DOI/URL entries to the task JSON `references`. Example:

```json
"references": [
  {"id": "paper-1", "kind": "file", "path": "references/paper.pdf", "role": "main_text"},
  {"id": "si-1", "kind": "file", "path": "references/si.pdf", "role": "supporting_information", "parent_id": "paper-1"}
]
```

2. Extract page-level text and evidence:

```bash
oea literature path/to/task.json --output runs/demo-literature
```

3. The agent or user reads the page text files and `method-evidence.json` under `runs/demo-literature/`, decides which values come from the paper, which are missing or conflicting, then fills `resolution.mode` (`literature` or `hybrid`) and `resolution.explicit_overrides` in the task JSON, and runs `oea plan ...`. Extracted values are candidates that "require context review"; they never overwrite the task automatically.

## Gaussian Compute Environment

Copy a template and fill it with `configured: true`:

```bash
cp configs/environments/local-computer.json my-local-env.json
# Edit my-local-env.json: choose gaussian.executable OR wrapper, set work_dir, scratch_dir, cores, memory_gb
oea doctor --environment my-local-env.json
```

- Local computer (`target=local_computer`): `connection.method=local`, `scheduler.kind=none`, direct Gaussian execution.
- Server over SSH (`remote_server` + `connection.method=ssh`): use an existing SSH config alias or host/user; `authentication` must be `ssh_config` or `agent`; `host_key_policy` must be `strict`. Never store passwords or private-key contents. Files are transferred via SSH stdin/stdout.
- Already on server (`connection.method=already_on_server`): the engine runs directly on the current machine without opening SSH.
- Scheduler is chosen independently: `none` (direct run), `pbs` (qsub/qstat), `slurm` (sbatch/squeue). PBS supports `queue/account/walltime`; Slurm supports `partition/account/walltime`.
- `gaussian.wrapper` is a wrapper program that reads `.gjf` from stdin and writes the Gaussian log to stdout (if you need a `g16.sh <id>` style wrapper, adapt its arguments inside the wrapper).

Before real computation, change the task JSON `execution.mode` from `prepare_only` to `execute` (both switches are required as explicit authorization):

```bash
oea run path/to/task.json --output runs/demo --environment my-local-env.json --execute
# Multi-round active-learning loop (submit/collect/select until complete or deadline)
oea watch --run runs/demo --environment my-local-env.json --execute --poll-seconds 300 --max-hours 72
```

Step-by-step control is also available: `oea submit --run ... --environment ... --execute`, `oea collect --run ...`, `oea advance --run ...`, `oea restart --run ... --execute`, `oea reconcile --run ... --id ... --scheduler-id ...`, `oea report --run ...`.

## Active Learning Screening

The default `screening.mode=active_learning`. When `screening.algorithms` is omitted, four algorithms run: `ridge`, `tanimoto_krr`, `random_forest`, `extra_trees`; an explicit non-empty list runs only those selected algorithms.

- Without historical labels, a common initial set is chosen by farthest-point sampling on full-molecule graph fingerprints.
- Each branch trains on common baseline labels + accepted labels previously selected by that branch; selection sees only its own training data and shares completed protocol-compatible DFT results.
- Cross-validation is grouped by monomer scaffold; training requires at least 10 accepted labels and at least 2 groups, otherwise the engine reports an error instead of fabricating scores.
- Budget counts deduplicated submission attempts (including retries); `submission_unknown` must be reconciled with the scheduler first; terminal failures do not block later rounds and are recorded in rejection tables/reports.
- Outputs: `labels.csv`, `report.md`, `round-comparison.json`, `branches/<algorithm>/round_xxx/{metrics,predictions,batch,training-labels}.json`.

## Run Directory (Typical)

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

## Using as an Agent / Skill

1. Install the engine and make sure `oea` is on PATH (`oea capabilities` lists algorithms, transports and schedulers).
2. Copy the whole `skills/organic-electrode-design/` directory into your agent's skills directory (for example Claude Code personal skills `~/.claude/skills/organic-electrode-design/`, or project `.claude/skills/`; place it according to the conventions of Codex or other platforms supporting the same Skill format). You can also open this repository in Claude Code and reference its `SKILL.md`.
3. Give the two monomer classes and the goal in natural language, for example:

   > Use NTCDA and aromatic diamines to design low HOMO–LUMO gap organic-electrode candidates; first compute on my computer (environment config in `my-local-env.json`) with a budget of 50 submissions.

The Skill guides the agent to confirm monomer roles, capping/connection rules (manual or automatic), references and compute environment, then create/check the task JSON, call `oea` for discovery, construction, preparation, calculation and active learning, and interpret reports. Detailed operational rules are in [SKILL.md](skills/organic-electrode-design/SKILL.md).

## Documentation

- [Architecture and module status](docs/architecture.md)
- [Portability and extension rules](docs/portability.md)
- [Validation and tests](docs/validation.md)
- [Task and result contracts](skills/organic-electrode-design/references/contracts.md)
- [Dianhydride–diamine chemistry and modeling](skills/organic-electrode-design/references/chemistry.md)
- [Manual/auto/literature rule resolution](skills/organic-electrode-design/references/resolution.md)
- [Active learning specification](skills/organic-electrode-design/references/active-learning.md)
- [Compute environment and connection rules](skills/organic-electrode-design/references/compute-environment.md)
- [Readiness report](reports/READINESS.md)

## Known Limitations

- Only neutral closed-shell singlets and single-segment geometry optimization are supported (no frequency/Link1/open-shell).
- Only one validated reaction/capping template `ab-nh-ch-capped-v1`; new linkages or end groups must be defined and validated separately.
- Products are virtual enumerated structures (`feasibility_status=virtual_unverified`); a generated structure does not mean it has been synthesized or experimentally verified.
- Literature extraction is regex/text based with page evidence; scanned PDFs or structure figures require OCR/visual review, and missing fields remain unresolved.
- Real Gaussian 16/09 end-to-end calculations are not part of automated tests; `oea doctor` only verifies configuration/command availability and cannot replace a small trial calculation.
- PubChem availability, rate limits and result counts are controlled externally; reaching a limit sets `truncated=true`.

## License

[MIT](LICENSE)
