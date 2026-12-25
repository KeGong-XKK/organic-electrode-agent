# Organic Electrode Agent

[简体中文](README.md) | **English**

GitHub repository: <https://github.com/KeGong-XKK/organic-electrode-agent>

Give two reactive monomer classes — built-in templates cover dianhydride+diamine, diacid+diamine, dialdehyde+diamine, diisocyanate+diol and diacid+diol; other classes can be authored by the agent as a declarative template JSON and validated. Connection/capping is resolved by **user specification > supplied references > web search > unique template default**. The tool automatically:

1. searches PubChem online for candidate monomers (you may also give SMILES or names directly); when more valid molecules are found than the number to build, it selects a diverse subset covering different scaffold types and structural fingerprints;
2. builds A–B finite molecular models from a declarative reaction template, 3D conformers and Gaussian input files;
3. runs Gaussian to compute HOMO–LUMO gaps and screens low-gap candidates with active learning (default: Ridge, Tanimoto-KRR, Random Forest, Extra Trees).

> Note: products are virtual computational models; a finite-model orbital gap is not a real polymer band gap or electrode performance. Before real Gaussian calculations, validate a small sample in your own environment.

## Option 1: Let an AI Agent do it (easiest)

**Step 1: Install the engine**

```bash
git clone git@github.com:KeGong-XKK/organic-electrode-agent.git
cd organic-electrode-agent
python -m pip install -e .
```

**Step 2: Copy the Skill into your agent's skills directory**

Copy the whole `skills/organic-electrode-design/` folder, for example for Claude Code:

```text
~/.claude/skills/organic-electrode-design/
```

**Step 3: Tell the agent in one sentence**

> Use NTCDA and aromatic diamines to design low HOMO–LUMO gap organic-electrode candidates. First search PubChem and build 50 candidate molecules; compute with Gaussian on my computer (environment config in `my-local-env.json`) with at most 50 submissions.

**You must explicitly specify how many candidate molecules to build** (state it in the conversation, or let the agent ask you first; it is stored as `budget.max_candidates`). The agent will not silently reuse the 20/50 numbers from examples. Before running any command, the agent reads `SKILL.md` and confirms: (1) the two monomer classes and which polymerizes with which, with fixed/list/searched inputs; (2) whether you specify the connection/capping mode, otherwise whether references exist, otherwise web search plus a validated declarative template; (3) how many candidate molecules to build (active-learning initial/batch sizes default to auto from the actual candidate count); (4) whether the calculation protocol is specified or comes from references; and before Gaussian submission, the execution environment. It then creates the task file and runs `oea` for the remaining steps.

## Option 2: Run commands yourself

### Step 1: Install and check

```bash
python -m pip install -e .
oea capabilities
```

### Step 2: Try a demo without Gaussian

```bash
oea run examples/minimal-auto.json --output runs/demo
```

This runs “monomer discovery/input → molecule construction → conformers and Gaussian inputs” and does not submit calculations. Results in `runs/demo/`:

- `candidates.json`: generated candidate molecules
- `geometry-report.json`: 3D conformer success/failure
- `inputs/*.gjf`: Gaussian input previews
- `report.md`: stage summary
- `resolution-report.json`: which settings were auto-inferred or template defaults

`examples/minimal-auto.json` explicitly lists only PMDA and 12 diamines; capping rules and calculation protocol are selected by `auto` mode and their origins recorded (the example's “build up to 20 candidates” is only a demo setting). **Your own task must specify how many molecules to build**: edit `budget.max_candidates` (total unique candidate molecules after deduplication) and make `components.a.max_candidates` / `components.b.max_candidates` large enough, then check `candidate_count` in `build-report.json`. To use your own monomers, copy this file and edit only `components.a` and `components.b`:

```json
"components": {
  "a": {"role": "dianhydride", "input": {"mode": "smiles", "value": "YOUR DIANHYDRIDE SMILES"}, "max_candidates": 1},
  "b": {"role": "diamine", "input": {"mode": "list", "items": [
    {"mode": "smiles", "value": "DIAMINE 1 SMILES"},
    {"mode": "name", "value": "PubChem name of diamine 2"}
  ]}, "max_candidates": 10}
}
```

To fix one dianhydride and search diamines automatically, change `b.input` to:

```json
{"mode": "class", "value": "aromatic_primary_diamine"}
```

### Step 3: Configure Gaussian and run real calculations

1. Copy an environment template, e.g. for a local computer:

   ```bash
   cp configs/environments/local-computer.json my-local-env.json
   ```

2. Edit `my-local-env.json`:
   - set `configured` to `true`
   - set `gaussian.executable` to your Gaussian executable (or use `gaussian.wrapper`)
   - set `work_dir`, `scratch_dir` to writable directories
   - set `resources.cores`, `resources.memory_gb`

3. Check the environment:

   ```bash
   oea doctor --environment my-local-env.json
   ```

4. Copy your task file and change `"execution": {"mode": "prepare_only", ...}` to `"mode": "execute"`.

5. Run calculations (local direct, or server SSH/PBS/Slurm):

   ```bash
   oea run task.json --output runs/demo --environment my-local-env.json --execute
   oea watch --run runs/demo --environment my-local-env.json --execute --poll-seconds 300 --max-hours 72
   ```

`watch` repeats “submit/collect → active learning selects next batch” until screening completes or reaches the deadline. Final outputs: `runs/demo/report.md` and `runs/demo/labels.csv`.

For a server: copy `configs/environments/ssh-slurm-server.json` or `ssh-pbs-server.json` and fill the SSH config alias (or host/user) and scheduler fields; connection method and scheduler (`pbs`/`slurm`) are configured separately. Never store passwords or private-key contents.

## Using Reference Papers (Optional)

If you have a paper or supporting information, you can let the agent read it or run the extraction yourself.

**Option A: let the agent read the paper and determine methods**

Put the files near your task file (e.g. `references/paper.pdf`, `references/si.pdf`) and tell the agent:

> I have reference files: main text `references/paper.pdf` and SI `references/si.pdf`. First read the paper to determine the calculation method and model, then build 50 NTCDA–aromatic-diamine candidates and compute them with that protocol.

The agent runs `oea literature` to extract page-level text and candidate parameters, reviews page numbers/excerpts, writes confirmed method/basis/dispersion/solvent settings into `resolution.explicit_overrides` in the task JSON with justification, and leaves unreported fields unresolved or clearly marked as template defaults. When the user did not specify a connection/capping mode and supplied references, the agent derives the linkage and capping from the reviewed reference pages (recorded in `resolution.connection_source` / `resolution.evidence`); without references it searches the web for computational modeling conventions and records web evidence; only when both are inconclusive does it fall back to a role-unique built-in template and says so.

**Option B: run it yourself**

1. Put the paper near the task file and add relative paths to `references` in the task JSON:

```json
"references": [
  {"id": "paper-1", "kind": "file", "path": "references/paper.pdf", "role": "main_text"},
  {"id": "si-1", "kind": "file", "path": "references/si.pdf", "role": "supporting_information", "parent_id": "paper-1"}
]
```

2. Run extraction:

```bash
oea literature task.json --output runs/demo-literature
```

3. Read the page `.txt` files and `method-evidence.json` under `runs/demo-literature/` (page numbers, figure/table locators, excerpts, candidate method/basis/solvent, conflicts), write confirmed settings into `resolution.explicit_overrides`, then run the normal workflow.

A runnable literature example is included (its text is a synthetic demo, not a real paper):

```bash
oea literature examples/literature-example.json --output runs/lit-demo
```

Details: [docs/usage.en.md](docs/usage.en.md).

## Command Cheat Sheet

| Command | Purpose |
| --- | --- |
| `oea capabilities` | Show supported algorithms, built-in templates, transports and schedulers |
| `oea templates` | List built-in reaction templates |
| `oea template validate templates/custom.json` | Validate a custom declarative template and run its examples |
| `oea run task.json --output runs/demo` | Preparation only (no job submission) |
| `oea doctor --environment env.json` | Check Gaussian environment configuration |
| `oea run task.json --output runs/demo --environment env.json --execute` | Run one calculation cycle |
| `oea watch --run runs/demo --environment env.json --execute` | Keep running active-learning cycles until complete |
| `oea report --run runs/demo` | Regenerate report |
| `oea literature task.json --output runs/lit` | Extract literature methods and evidence |
| `python scripts/validate_design.py` | Offline check of examples and environment templates |

Other step commands: `oea plan`, `oea discover`, `oea build`, `oea prepare`, `oea submit`, `oea collect`, `oea advance`, `oea restart`, `oea reconcile`.

## Important Notes

- The number of candidate molecules to build is explicitly specified by the user (`budget.max_candidates`); the program never guesses it. “Number of molecules to build” and “Gaussian submission budget” are separate: the latter is controlled by `budget.max_job_submissions`.
- Active-learning `initial_samples`/`batch_size` may be omitted or `"auto"`: after geometry preparation the engine derives them from the actual ready candidate count N (N=10 → 10; otherwise `min(max(10, ceil(0.4N)), N-1)`; batch `max(1, min(10, ceil(0.1N)))`) and reports them in `screening-report.json` and `report.md`. Fewer than 10 actual candidates is an explicit error.
- Real tasks must take the calculation protocol from the user or verified references; simple smoke-test protocols (e.g. HF/STO-3G + Loose + CalcFC) are for workflow validation only, not scientific conclusions.
- When PubChem database results exceed the build count, a diverse subset is selected by Murcko scaffold coverage + Morgan fingerprint diversity instead of taking only the first records; user-supplied SMILES lists keep their given order.
- Five declarative templates are built in: `dianhydride-diamine-imidization-v1` (legacy `ab-nh-ch-capped-v1`), `diacid-diamine-amide-v1`, `dialdehyde-diamine-imine-v1`, `diisocyanate-diol-urethane-v1`, `diacid-diol-ester-v1`; new templates keep unreacted terminal groups. Custom templates are referenced via task `template_files`, checked by `oea template validate`; the engine only interprets declarative JSON and never executes generated code.
- The legacy N–H/C–H cap removes the second amine and adds H, so o/m/p phenylenediamines collapse to one product; count samples by unique computed structures (`merged_duplicate_products` in `build-report.json`).
- Four algorithms are used by default; an explicit algorithm list runs only those selected. Training needs at least 10 accepted labels and 2 scaffold groups.
- Only neutral closed-shell singlets and single-segment geometry optimization are supported; without frequency verification `minimum_verified=false`.
- Real Gaussian 16/09 end-to-end calculations are not validated in automated tests; run a small-budget trial first. Windows Gaussian 09W/16W local execution requires `gaussian.input_mode: "file_args"` (`g09.exe input.gjf output.out`) and `gaussian.executable_dir` (or `GAUSS_EXEDIR` derived from an absolute executable path).
- Literature regex extraction provides leads only; an agent/human must review page evidence; not-found fields are `not_detected_in_extracted_text` (`absence_verified=false`), not proof the paper omitted them.
- Active-learning branches share deduplicated DFT attempts and the global terminal-failure set (`failure_policy=global_shared_infeasible`); see `round-comparison.json` / `report.md` for branch logical queries and global cost.
- PubChem discovery is a bounded candidate snapshot (`MaxRecords`/`max_requests`) with funnel statistics; it is not exhaustive PubChem coverage.
- Initial-set failures are replenished deterministically; changing only `execution.mode` from `prepare_only` to `execute` can reuse the run directory after re-running `plan`/`run`; other changes need a new directory.

## Full Documentation

- [Documentation index](docs/README.md) / [Project file map](docs/file-map.md) / [End-to-end test flows](e2e/README.md)
- [Detailed Usage Guide (Chinese)](docs/usage.md) / [Detailed Usage Guide (English)](docs/usage.en.md)
- [Agent Skill](skills/organic-electrode-design/SKILL.md)
- [Rule resolution and literature](skills/organic-electrode-design/references/resolution.md)
- [Dianhydride–diamine chemistry and modeling](skills/organic-electrode-design/references/chemistry.md)
- [Task configuration contract](skills/organic-electrode-design/references/contracts.md)
- [Compute environment and connections](skills/organic-electrode-design/references/compute-environment.md)
- [Active learning rules](skills/organic-electrode-design/references/active-learning.md)
- [Declarative reaction templates and connection/capping resolution](skills/organic-electrode-design/references/reaction-templates.md)
- [Validation and tests](docs/validation.md) / [Readiness report](reports/READINESS.md) / [Scientific review](docs/reviews/SCI_REVIEW.md)

## License

[MIT](LICENSE)
