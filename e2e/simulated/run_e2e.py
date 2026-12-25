"""Small end-to-end validation: build -> [SIMULATED Gaussian] -> active learning.

No Gaussian executable exists on this machine; this script uses an explicitly
labelled simulated executor and writes Gaussian-format logs with simulated gaps.
It validates workflow mechanics only, not real DFT or material performance.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
def find_repo(start):
    for candidate in (start, *start.parents):
        if (candidate / "src" / "organic_electrode").is_dir():
            return candidate
    return start.parent / "organic-electrode-agent"


REPO = find_repo(HERE)
os.chdir(REPO)
sys.path.insert(0, str(REPO / "src"))

def repo_relative(path):
    try:
        return Path(path).relative_to(REPO).as_posix()
    except ValueError:
        return str(path)



from organic_electrode import workflow as w  # noqa: E402
from organic_electrode.common import read_json, save_json  # noqa: E402

SMILES_B = [
    "NCCN", "NCCCN", "NCCCCN", "NCCCCCN", "NCCCCCCN", "NCCCCCCCN", "NCCCCCCCCN",
    "NCCCCCCCCCN", "Nc1ccc(N)cc1", "Nc1ncc(N)cc1", "Cc1cc(N)ccc1N", "Nc1ccc2cc(N)ccc2c1",
]

TASK = {
    "schema_version": "0.2",
    "name": "E2E small test: diacid + diamine amide template",
    "reaction_template": "diacid-diamine-amide-v1",
    "components": {
        "a": {"role": "diacid", "input": {"mode": "smiles", "value": "O=C(O)c1ccc(C(=O)O)cc1"}, "max_candidates": 1},
        "b": {"role": "diamine",
              "input": {"mode": "list", "items": [{"mode": "smiles", "value": s} for s in SMILES_B]},
              "max_candidates": 12},
    },
    "discovery": {"provider": "pubchem", "max_requests": 100, "max_retries": 3, "use_cache": True},
    "model": None,
    "quantum": None,
    "budget": {"max_candidates": 12, "max_job_submissions": 30, "max_concurrent_jobs": 2, "max_retries_per_molecule": 2},
    "screening": {"mode": "active_learning", "objective": "minimize_gap", "initial_samples": "auto",
                  "batch_size": "auto", "max_rounds": 2, "acquisition": "lowest_predicted_gap",
                  "branch_policy": "independent_shared_dft", "failure_policy": "global_shared_infeasible"},
    "execution": {"mode": "prepare_only", "environment": None},
    "task_kind": "design_request",
    "resolution": {
        "mode": "hybrid", "allow_template_defaults": True, "explicit_overrides": {},
        "on_ambiguity": "record_alternatives_and_ask", "connection_source": "user_specified",
        "evidence": [{"kind": "user",
                      "note": "E2E test: user explicitly selected diacid-diamine-amide-v1 "
                              "(amide linkage, open COOH/NH2 terminal groups)."}],
    },
    "references": [],
}

ENV = {
    "document_kind": "compute_environment", "schema_version": "0.2", "configured": True,
    "target": "local_computer", "connection": {"method": "local"}, "scheduler": {"kind": "none"},
    "gaussian": {"executable": "SIMULATED_G16_NOT_INSTALLED", "wrapper": None},
    "work_dir": repo_relative(HERE / "simulated_work"), "scratch_dir": repo_relative(HERE / "simulated_scratch"),
    "resources": {"cores": 1, "memory_gb": 2},
}


def gaussian_like_log(identifier, elements, coords, route, gap):
    """Gaussian-format log accepted by the parser; gap is SIMULATED from the ID hash."""
    lines = [route, " ----------------", identifier, " Charge = 0 Multiplicity = 1", f" NAtoms= {len(elements)}",
             " Standard orientation:", " ----------------", " Center Atomic Atomic Coordinates",
             " Number Number Type X Y Z", " ----------------"]
    for i, (z, xyz) in enumerate(zip(elements, coords), 1):
        lines.append(f" {i} {z} 0 {xyz[0]:.8f} {xyz[1]:.8f} {xyz[2]:.8f}")
    lines += [" ----------------", " SCF Done: E(RB3LYP) = -100.0 A.U.",
              " Alpha occ. eigenvalues -- -0.30000000 -0.20000000",
              f" Alpha virt. eigenvalues -- {-0.2 + gap / 27.211386245988:.8f} 0.50000000",
              " Optimization completed.", " Normal termination of Gaussian 16"]
    return "\n".join(lines) + "\n"


class SimulatedExecutor:
    """Explicit simulation double: deterministic fake gap from candidate ID hash."""
    launches = []

    def __init__(self, env):
        self.env = env

    def doctor(self):
        return {"status": "SIMULATED_GAUSSIAN", "note": "no real Gaussian executed"}

    def target_dir(self, run_id, identifier, attempt):
        return str(Path(self.env["work_dir"]) / run_id / identifier / f"attempt_{attempt:03}")

    def launch(self, local, target, identifier):
        from rdkit import Chem
        SimulatedExecutor.launches.append(identifier)
        text = (Path(local) / f"{identifier}.gjf").read_text(encoding="utf-8")
        qroute = next(line for line in text.splitlines() if line.startswith("#"))
        rows = [line.split() for line in text.split("\n0 1\n")[1].strip().splitlines()]
        elements = [Chem.GetPeriodicTable().GetAtomicNumber(row[0]) for row in rows]
        positions = [tuple(map(float, row[1:])) for row in rows]
        gap = 1 + int(hashlib.sha256(identifier.encode()).hexdigest()[:4], 16) / 65536
        Path(target).mkdir(parents=True, exist_ok=True)
        (Path(target) / f"{identifier}.out").write_text(
            gaussian_like_log(identifier, elements, positions, qroute, gap), encoding="utf-8")
        return {"state": "finished", "scheduler_id": None, "returncode": 0}

    def retrieve(self, target, local, identifier):
        shutil.copyfile(Path(target) / f"{identifier}.out", Path(local) / f"{identifier}.out")
        return True


def cli(*args):
    command = [sys.executable, "-m", "organic_electrode", *args]
    env = dict(os.environ, PYTHONPATH=str(REPO / "src"), PYTHONIOENCODING="utf-8")
    result = subprocess.run(command, cwd=REPO, env=env, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    record = {"command": command[2:], "returncode": result.returncode,
              "stdout": (result.stdout or "").strip(), "stderr": (result.stderr or "").strip()}
    history.append(record)
    if result.returncode != 0:
        raise RuntimeError(f"CLI failed: {command}\n{result.stdout}\n{result.stderr}")
    return json.loads(result.stdout)


history = []
task_path = HERE / "task.json"
env_path = HERE / "env.json"
run_dir = HERE / "run"
if run_dir.exists():
    shutil.rmtree(run_dir)
if (HERE / "simulated_work").exists():
    shutil.rmtree(HERE / "simulated_work")
(HERE / "simulated_scratch").mkdir(exist_ok=True)

save_json(task_path, TASK)
save_json(env_path, ENV)

gaussian_lookup = {
    "which_g16": shutil.which("g16"), "which_g09": shutil.which("g09"),
    "C_G16W_entries": sorted(p.name for p in Path("C:/G16W").glob("*")) if Path("C:/G16W").exists() else None,
    "C_g16w_entries": sorted(p.name for p in Path("C:/g16w").glob("*")) if Path("C:/g16w").exists() else None,
    "home_Gaussian_entries": sorted(p.name for p in (Path.home() / "Gaussian").glob("*"))
    if (Path.home() / "Gaussian").exists() else None,
}

# 1) plan in prepare_only through CLI
step_plan_prepare = cli("plan", str(task_path), "--output", str(run_dir))
# 2) switch execution.mode and re-plan in the same directory (E fix)
TASK["execution"]["mode"] = "execute"
save_json(task_path, TASK)
step_plan_execute = cli("plan", str(task_path), "--output", str(run_dir))
# 3) discover/build/prepare via CLI
step_discover = cli("discover", "--run", str(run_dir))
step_build = cli("build", "--run", str(run_dir))
step_prepare = cli("prepare", "--run", str(run_dir))

# 4) active-learning loop using the explicitly simulated executor
cycles = []
for cycle in range(1, 8):
    w.submit(run_dir, env_path, SimulatedExecutor)
    w.collect(run_dir, SimulatedExecutor)
    result = w.advance(run_dir)
    w.report(run_dir)
    cycles.append({"cycle": cycle, "status": result["status"],
                   "pending": result.get("pending", []), "replenished": result.get("replenished", []),
                   "launches_total": len(SimulatedExecutor.launches)})
    if result["status"] == "complete":
        break

state = w.state_load(run_dir)
manifest = read_json(run_dir / "manifest.json")
resolution = read_json(run_dir / "resolution-report.json")
build_report = read_json(run_dir / "build-report.json")
discovery_report = read_json(run_dir / "discovery-report.json")
comparison = read_json(run_dir / "round-comparison.json")
screening_report = read_json(run_dir / "screening-report.json") if (run_dir / "screening-report.json").exists() else {}
labels = (run_dir / "labels.csv").read_text(encoding="utf-8").splitlines()
summary = {
    "gaussian_lookup": gaussian_lookup,
    "simulated_result": True,
    "simulation_note": "No real Gaussian executed; gaps are deterministic simulated values derived from candidate ID hashes.",
    "cli_history": history,
    "build_report": build_report,
    "screening_report": screening_report,
    "discovery_funnel": discovery_report.get("funnel"),
    "resolution": {"connection_source": resolution.get("connection_source"),
                   "template": resolution.get("template"), "evidence": resolution.get("evidence")},
    "manifest": {key: manifest.get(key) for key in ("run_id", "task_digest", "template_id", "template_digest",
                                                    "template_source", "connection_source", "authorization_history")},
    "cycles": cycles,
    "accepted_labels": len(state["labels"]),
    "labels_csv": labels,
    "round_comparison": comparison,
}
def active_learning_markdown(run_dir):
    initial = read_json(run_dir / "initial-selection.json")
    candidates = read_json(run_dir / "candidates.json")
    lines = [
        "## 主动学习过程", "",
        f"- 初始集（farthest-first 多样性）：`{len(initial)}` / `{len(candidates)}` 个候选（`initial-selection.json`），先完成第一批计算。",
        "- 四个分支各自以共同初始集 + 本分支已选标签训练，做骨架分组交叉验证并预测未选候选，按预测 gap 升序选 `batch_size` 个：", "",
        "| Algorithm | Round | Selected IDs (predicted gap eV) | Training labels | CV MAE (eV) | Final training labels | Final CV MAE (eV) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for branch in sorted(path for path in (run_dir / "branches").iterdir() if path.is_dir()):
        final = read_json(branch / "final" / "metrics.json")
        for round_dir in sorted(branch.glob("round_*")):
            batch = read_json(round_dir / "batch.json")
            metrics = read_json(round_dir / "metrics.json")
            selected = ", ".join(f"{row['id']} ({row['predicted_gap_ev']:.3f})" for row in batch)
            lines.append(
                f"| {branch.name} | {round_dir.name.replace('round_', '')} | {selected} | "
                f"{len(metrics.get('training_ids', []))} | {metrics['metrics']['mae_ev']:.3f} | "
                f"{len(final.get('training_ids', []))} | {final['metrics']['mae_ev']:.3f} |")
    lines += [
        "", "- 每轮选样与训练证据：`branches/<algorithm>/round_NNN/{batch,predictions,metrics,training-labels}.json`；"
        "最终重训：`branches/<algorithm>/final/`；全局/分支成本：`round-comparison.json` 与 `report.md`。",
    ]
    return "\n".join(lines)


save_json(HERE / "e2e_result.json", summary)

active_block = active_learning_markdown(run_dir)
report = f"""# E2E 测试报告（2026-12-25）

## 1. 真实 Gaussian 可用性检查

```json
{json.dumps(gaussian_lookup, ensure_ascii=False, indent=2)}
```

本机未发现可用的 Gaussian 可执行文件/许可（PATH 无 `g16`/`g09`，`C:/G16W`、`C:/g16w`、`~/Gaussian` 为空目录）。本次运行使用**明确标注的模拟执行器** `SIMULATED_GAUSSIAN`：它输出 Gaussian 格式日志供解析器验收，gap 由候选 ID 的 SHA-256 摘要生成（模拟值）。**这只验证“构建 → 日志验收 → 主动学习筛选”的流程连通性，不代表真实 DFT 结果、方法可靠性或材料性能。**

## 2. 任务与命令行步骤

- 模板：`diacid-diamine-amide-v1`（model `ab-amide-open-v1`，保留末端 COOH/NH2）
- 单体：A = 对苯二甲酸；B = {len(SMILES_B)} 个二胺（8 个直链脂肪二胺 + 4 个芳杂环二胺）
- 连接来源：`connection_source = user_specified`（用户显式指定酰胺模板），evidence 已写入任务与 `resolution-report.json`
- `budget.max_candidates = 12`，`initial_samples = auto`，`batch_size = auto`（由 `prepare` 按实际 ready 候选数计算：`{json.dumps(screening_report, ensure_ascii=False)}`），`max_rounds = 2`，四算法默认，`failure_policy = global_shared_infeasible`

执行步骤（`e2e_result.json` 的 `cli_history` 保留原始命令与输出）：

1. `oea plan task.json --output run`（prepare_only）→ `{step_plan_prepare.get('status')}`
2. 修改 `execution.mode = execute` 后同目录 `oea plan` → `{step_plan_execute.get('status')}`（manifest `authorization_history` 记录 `{manifest.get('authorization_history')}`）
3. `oea discover --run run` → counts `{discovery_report.get('counts')}`
4. `oea build --run run` → candidate_count `{build_report.get('candidate_count')}`, template `{build_report.get('template_id')}`, funnel `{build_report.get('funnel')}`
5. `oea prepare --run run` → ready `{step_prepare.get('ready')}`, initial `{len(step_prepare.get('initial', []))}`
6. 模拟 Gaussian 作业提交/收集/推进/报告循环直到 `complete`（`advance` 返回 `{cycles[-1]['status']}`）

## 3. 结果摘要

- 候选分子数：`{build_report.get('candidate_count')}`；构建合并重复母体对：`{build_report.get('funnel', {}).get('merged_duplicate_products')}`
- 验收标签数（模拟）：`{len(state['labels'])}`
- 模拟提交尝试（去重分子数）：`{len(set(SimulatedExecutor.launches))}` 个唯一候选，`{comparison['global_cost']['unique_attempts']}` 次尝试
- 全局成本：`{json.dumps(comparison['global_cost'], ensure_ascii=False)}`
- 分支成本：`{json.dumps(comparison['branch_cost'], ensure_ascii=False)}`
- 状态：`{state['stage']}`；`labels.csv` 行数（含表头）：`{len(labels)}`
- 输出目录：`{run_dir}`（含 `structures/*.mol`、`inputs/*.gjf`、`jobs/`、`branches/`、`labels.csv`、`report.md`、`round-comparison.json`、`manifest.json`）

{active_block}

## 4. 结论与限制

- 流程层面：声明式模板构建、准备的 GJF/日志解析验收、共享 DFT 去重、四分支主动学习循环、失败策略成本报告、同目录授权转换与 manifest/模板来源记录均已跑通。
- 科学层面：本机无真实 Gaussian，模拟 gap 与分子结构无真实物理关系；不能据此宣称 DFT 方法有效、筛选优于基线或候选具有电极性能。真实部署前需在用户配置的 Gaussian 环境用同一任务先做小样本试算。
- 复现：运行 `python run_e2e.py`（在 `{HERE}` 目录）；原始结果见 `e2e_result.json`。
"""
(HERE / "e2e_report.md").write_text(report, encoding="utf-8")
print(json.dumps({
    "status": state["stage"], "candidates": build_report.get("candidate_count"),
    "labels": len(state["labels"]), "unique_launches": len(set(SimulatedExecutor.launches)),
    "attempts": comparison["global_cost"]["unique_attempts"],
    "folder": str(HERE),
}, ensure_ascii=False, indent=2))
