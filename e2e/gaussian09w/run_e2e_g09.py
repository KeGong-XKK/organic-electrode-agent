"""Small REAL Gaussian 09W end-to-end validation: build -> Gaussian -> active learning.

Test-only simplification: HF/STO-3G with Loose convergence and an initial
finite-difference Hessian (CalcFC). This is only to verify that the workflow and
Gaussian execution work; real tasks must take their method/basis/solvation from
the user's specification or reviewed literature. Engine defaults are unchanged.
"""
import json
import os
import shutil
import subprocess
import sys
import time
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
from organic_electrode.common import now, read_json, save_json  # noqa: E402
from organic_electrode.execution import Executor  # noqa: E402

GAUSSIAN_DIR = "F:/G09W"
GAUSSIAN_EXE = "F:/G09W/g09.exe"

SMILES_B = [
    "NCCN", "NCCCN", "NCCCCN", "NCC(C)CN", "NCC(C)(C)CN", "NCC(O)CN",
    "Nc1ccc(N)cc1", "Nc1ncc(N)cc1", "Nc1cc(N)sc1", "Nc1cc(N)oc1", "NC1CCCCC1N",
]

TEST_QUANTUM = {
    "method": "HF",
    "basis": "STO-3G",
    "dispersion": None,
    "solvation": None,
    "charge": 0,
    "multiplicity": 1,
    "optimization_max_cycles": 30,
    "optimization_convergence": "loose",
    "optimization_hessian": "initial",
    "frequency": False,
}

TASK = {
    "schema_version": "0.2",
    "name": "E2E real Gaussian 09W smoke test (TEST-ONLY simple method HF/STO-3G)",
    "reaction_template": "diacid-diamine-amide-v1",
    "components": {
        "a": {"role": "diacid", "input": {"mode": "smiles", "value": "O=C(O)C(=O)O"}, "max_candidates": 1},
        "b": {"role": "diamine",
              "input": {"mode": "list", "items": [{"mode": "smiles", "value": s} for s in SMILES_B]},
              "max_candidates": 11},
    },
    "discovery": {"provider": "pubchem", "max_requests": 100, "max_retries": 3, "use_cache": True},
    "model": {"template": "ab-amide-open-v1", "stereochemistry": "preserve_and_flag_unspecified",
              "max_products_per_pair": 4, "num_conformers": 1, "seed": 12020},
    "quantum": TEST_QUANTUM,
    "budget": {"max_candidates": 11, "max_job_submissions": 30, "max_concurrent_jobs": 1, "max_retries_per_molecule": 1},
    "screening": {"mode": "active_learning", "objective": "minimize_gap", "initial_samples": "auto",
                  "batch_size": "auto", "max_rounds": 1, "acquisition": "lowest_predicted_gap",
                  "branch_policy": "independent_shared_dft", "failure_policy": "global_shared_infeasible"},
    "execution": {"mode": "execute", "environment": None},
    "task_kind": "design_request",
    "resolution": {
        "mode": "hybrid", "allow_template_defaults": True, "explicit_overrides": {},
        "on_ambiguity": "record_alternatives_and_ask", "connection_source": "user_specified",
        "evidence": [{"kind": "user",
                      "note": "User specified diacid-diamine-amide-v1 and a TEST-ONLY simple HF/STO-3G protocol "
                              "to verify the pipeline with local Gaussian 09W; real protocols must come from the "
                              "user or reviewed literature."}],
    },
    "references": [],
}

ENV = {
    "document_kind": "compute_environment", "schema_version": "0.2", "configured": True,
    "target": "local_computer", "connection": {"method": "local"}, "scheduler": {"kind": "none"},
    "gaussian": {"executable": GAUSSIAN_EXE, "wrapper": None,
                 "input_mode": "file_args", "executable_dir": GAUSSIAN_DIR},
    "work_dir": repo_relative(HERE / "g09_work"), "scratch_dir": repo_relative(HERE / "g09_scratch"),
    "resources": {"cores": 4, "memory_gb": 1},
    "timeout_seconds": 3600,
}


class LoggingG09Executor(Executor):
    """Real engine executor (blocking local file_args launch) with console progress logging."""

    events = []

    @classmethod
    def reset(cls):
        cls.events = []

    def launch(self, local, target, identifier):
        import time as _time
        start = _time.time()
        self.events.append({"at": now(), "event": "launch", "id": identifier})
        print(f"[{now()}] launch {identifier}", flush=True)
        result = super().launch(local, target, identifier)
        self.events.append({"at": now(), "event": "finish", "id": identifier,
                            "returncode": result.get("returncode"), "seconds": round(_time.time() - start, 1)})
        print(f"[{now()}] finish {identifier} returncode={result.get('returncode')} "
              f"seconds={round(_time.time() - start, 1)}", flush=True)
        return result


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
for folder in (run_dir, HERE / "g09_work", HERE / "g09_scratch"):
    if folder.exists():
        shutil.rmtree(folder)
(HERE / "g09_work").mkdir(parents=True, exist_ok=True)
(HERE / "g09_scratch").mkdir(parents=True, exist_ok=True)
save_json(task_path, TASK)
save_json(env_path, ENV)
LoggingG09Executor.reset()

# 1) CLI checks and preparation
step_doctor = cli("doctor", "--environment", str(env_path))
step_plan = cli("plan", str(task_path), "--output", str(run_dir))
step_discover = cli("discover", "--run", str(run_dir))
step_build = cli("build", "--run", str(run_dir))
step_prepare = cli("prepare", "--run", str(run_dir))
print("prepared:", len(step_build), "candidates;", step_prepare.get("ready"), "ready", flush=True)

# 2) real Gaussian active-learning loop (sequential; each job uses %nprocshared=4)
cycles = []
started = time.time()
for outer in range(8):
    w.submit(run_dir, env_path, LoggingG09Executor)
    w.collect(run_dir, LoggingG09Executor)
    restarted = w.restart(run_dir, LoggingG09Executor)
    if restarted.get("restarted"):
        print("restarted:", restarted, flush=True)
        w.collect(run_dir, LoggingG09Executor)
    result = w.advance(run_dir)
    w.report(run_dir)
    state = w.state_load(run_dir)
    cycles.append({"outer": outer + 1, "at": now(), "status": result["status"],
                   "accepted": len(state["labels"]), "attempts": len(state["attempts"]),
                   "pending": result.get("pending", [])})
    print(f"[{now()}] advance -> {result['status']} accepted={len(state['labels'])} "
          f"attempts={len(state['attempts'])}", flush=True)
    if result["status"] == "complete":
        break
elapsed = round(time.time() - started, 1)

state = w.state_load(run_dir)
manifest = read_json(run_dir / "manifest.json")
resolution = read_json(run_dir / "resolution-report.json")
build_report = read_json(run_dir / "build-report.json")
comparison = read_json(run_dir / "round-comparison.json")
screening_report = read_json(run_dir / "screening-report.json") if (run_dir / "screening-report.json").exists() else {}
labels = sorted(state["labels"].values(), key=lambda r: (r["gap_ev"], r["id"]))
outputs = sorted(str(path.relative_to(HERE)) for path in (run_dir / "jobs").glob("*/*/*.out"))
gaussian_version = ""
if outputs:
    for line in (HERE / outputs[0]).read_text(errors="replace").splitlines():
        if "Gaussian 09:" in line:
            gaussian_version = line.strip()
            break
summary = {
    "real_gaussian": True,
    "gaussian_executable": GAUSSIAN_EXE,
    "gaussian_version": gaussian_version,
    "test_only_protocol": TEST_QUANTUM,
    "test_only_note": "HF/STO-3G with Loose convergence and CalcFC was used only to speed up this pipeline smoke test. "
                      "Real tasks must obtain method/basis/dispersion/solvation from the user or reviewed literature.",
    "cli_history": history,
    "doctor": step_doctor,
    "build_report": build_report,
    "screening_report": screening_report,
    "resolution": {"connection_source": resolution.get("connection_source"),
                   "template": resolution.get("template"), "evidence": resolution.get("evidence")},
    "manifest": {key: manifest.get(key) for key in ("run_id", "task_digest", "template_id", "template_digest",
                                                    "template_source", "connection_source", "python_version")},
    "cycles": cycles,
    "elapsed_seconds": elapsed,
    "accepted_labels": len(state["labels"]),
    "attempts": state["attempts"],
    "labels": labels,
    "round_comparison": comparison,
    "gaussian_outputs": outputs,
    "job_events": LoggingG09Executor.events,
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


save_json(HERE / "e2e_g09_result.json", summary)

active_block = active_learning_markdown(run_dir)
gap_lines = "\n".join(
    f"| {row['id']} | {row['homo_hartree']:.6f} | {row['lumo_hartree']:.6f} | {row['gap_ev']:.4f} | {row['log']} |"
    for row in labels)
report = f"""# 真实 Gaussian 09W 小规模端到端测试报告（2026-12-25）

## 1. 测试性质与限制

- 使用本机真实 Gaussian：`{GAUSSIAN_EXE}`（{gaussian_version or 'Gaussian 09W'}），通过引擎 `Executor` 的 Windows `input_mode=file_args` 路径调用（`g09.exe input.gjf output.out`，`GAUSS_EXEDIR=F:/G09W`），每个作业 `%nprocshared=4`。
- **测试专用简化方法**：`HF/STO-3G`，`dispersion=null`，`solvation=null`，`Opt=(MaxCycles=30,Loose,CalcFC)`，`num_conformers=1`。这些设置只在本测试任务 `task.json` 中显式给出，用于加快端到端连通性验证；**没有修改引擎默认方法**。
- **真实使用要求**：正式任务的计算方法、基组、色散、溶剂与几何收敛标准必须来自用户明确指定或经过页码核实的参考文献（`resolution.explicit_overrides` / `quantum`），不得沿用本测试的 HF/STO-3G 简化方案作为科学结论；HF/STO-3G 的 gap 数值不具材料筛选意义。
- 模板：`diacid-diamine-amide-v1`（保留 COOH/NH2 端基），A = 草酸；B = 11 个小分子二胺（含脂肪、苯、吡啶、噻吩、呋喃、环己烷骨架）。
- 主动学习：`initial_samples="auto"`、`batch_size="auto"`（由 `prepare` 按实际 ready 候选数计算：`{json.dumps(screening_report, ensure_ascii=False)}`）、`max_rounds=1`，四算法默认；本地顺序执行（`max_concurrent_jobs=1`，每个作业 4 共享内存核）；每分子最多重试 1 次。
- 连接来源：`connection_source=user_specified`（用户指定酰胺模板与测试用简化协议）。

## 2. 命令行准备步骤

- `oea doctor --environment env.json` → `{step_doctor.get('status')}`（target `{step_doctor.get('target')}`，scheduler `{step_doctor.get('scheduler')}`）
- `oea plan task.json --output run` → `{step_plan.get('status')}`
- `oea discover --run run` → counts `{read_json(run_dir / 'discovery-report.json').get('counts')}`
- `oea build --run run` → candidate_count `{build_report.get('candidate_count')}`, template `{build_report.get('template_id')}`, funnel `{build_report.get('funnel')}`
- `oea prepare --run run` → ready `{step_prepare.get('ready')}`, initial `{len(step_prepare.get('initial', []))}`

## 3. 真实 Gaussian 运行结果

- 状态：`{state['stage']}`；Gaussian 运行总耗时约 `{round(elapsed/60, 1)}` 分钟
- 候选分子数：`{build_report.get('candidate_count')}`（唯一结构）
- 真实 Gaussian 验收标签数：`{len(state['labels'])}`
- 提交尝试数：`{len(state['attempts'])}`；拒绝尝试：`{sum(1 for a in state['attempts'] if a['state'] == 'rejected')}`
- 全局成本：`{json.dumps(comparison['global_cost'], ensure_ascii=False)}`
- 分支成本：`{json.dumps(comparison['branch_cost'], ensure_ascii=False)}`
- 输出日志：`run/jobs/<id>/attempt_001/<id>.out`；Gaussian 工作目录：`g09_work/`

{active_block}

### 验收标签（真实 HF/STO-3G 计算，仅为流程验证）

| Candidate | HOMO (Hartree) | LUMO (Hartree) | Gap (eV) | Log |
| --- | --- | --- | --- | --- |
{gap_lines}

## 4. 结论

- 已使用本机真实 Gaussian 09W 跑通“声明式模板构建 → MMFF 构象/GJF → Gaussian 优化与轨道验收 → 主动学习四分支训练/选样/完成”的完整小规模流程，并生成 `labels.csv`、`report.md`、`round-comparison.json`、`branches/`。
- 这些数值来自 HF/STO-3G 测试协议，只能证明文件、执行、日志解析与筛选流程可用；不能用于论文结论或候选材料性能判断。真实任务请按用户指定或文献证据设置计算方法。
- 原始结果见 `e2e_g09_result.json`；复现脚本 `run_e2e_g09.py`。
"""
(HERE / "e2e_g09_report.md").write_text(report, encoding="utf-8")
print(json.dumps({
    "status": state["stage"], "candidates": build_report.get("candidate_count"),
    "labels": len(state["labels"]), "attempts": len(state["attempts"]),
    "elapsed_seconds": elapsed, "folder": str(HERE),
}, ensure_ascii=False, indent=2))
