"""Durable, resumable pipeline. Public commands serialize via the coordinator lock."""
import copy
import json
import sqlite3
from itertools import product
from pathlib import Path

from rdkit import Chem, rdBase

from . import __version__
from .chemistry import construct, geometry, scaffold, canonical
from .common import digest, need, now, read_json, save_json, save_csv, write_text, WorkflowError
from .config import resolve, route, load_environment
from .discovery import PubChem, discover_component
from .execution import Executor
from .gaussian_parser import parse, same_geometry
from .learning import diverse_initial, train_predict


def state_load(run):
    with sqlite3.connect(Path(run) / "state.sqlite") as db:
        db.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)")
        row = db.execute("SELECT value FROM state WHERE id=1").fetchone()
    return json.loads(row[0]) if row else {"baseline": [], "labels": {}, "branches": {}, "attempts": [], "stage": "planned"}


def state_save(run, state):
    with sqlite3.connect(Path(run) / "state.sqlite") as db:
        db.execute("INSERT INTO state(id,value) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value",
                   (json.dumps(state, allow_nan=False),))


def load_task(run):
    task = read_json(Path(run) / "resolved-task.json")
    manifest = read_json(Path(run) / "manifest.json")
    need(digest(task) == manifest["task_digest"], "Resolved task changed; create a new run")
    return task


def plan(task_path, run):
    run = Path(run)
    original = read_json(task_path)
    task, origins = resolve(original)
    if (run / "manifest.json").exists():
        need(read_json(run / "manifest.json")["task_digest"] == digest(task), "Run exists with different task; choose a new directory")
        return {"status": "already_planned", "run": str(run)}
    run.mkdir(parents=True, exist_ok=True)
    save_json(run / "request.json", original)
    save_json(run / "resolved-task.json", task)
    save_json(run / "resolution-report.json", {"field_defaults": origins, "explicit_overrides": original.get("resolution", {}).get("explicit_overrides", {}),
                                               "literature_review": "agent_required" if original.get("references") else "not_supplied"})
    save_json(run / "manifest.json", {"engine_version": __version__, "rdkit_version": rdBase.rdkitVersion,
                                     "task_digest": digest(task), "created": now(), "run_id": "R-" + digest(task)[:16]})
    state_save(run, state_load(run))
    return {"status": "planned", "algorithms": task["screening"]["algorithms"], "run": str(run)}


def discover(run):
    run = Path(run)
    task = load_task(run)
    if (run / "monomers.json").exists():
        return read_json(run / "monomers.json")
    client = PubChem(run / "sources", task["discovery"])
    result, rejected, truncated = {}, [], {}
    for side in ("a", "b"):
        records, bad, limited = discover_component(task["components"][side], client)
        result[side] = records
        rejected.extend(bad)
        truncated[side] = limited
    save_json(run / "discovery-rejections.json", rejected)
    diversity = {}
    for side, rows in result.items():
        inp = task["components"][side]["input"]
        entries = inp.get("items", []) if inp.get("mode") == "list" else [inp]
        diversity[side] = {
            "molecules": len(rows),
            "scaffolds": len({scaffold(row["smiles"]) for row in rows}),
            "selection": "user_supplied_order" if all(entry.get("mode") == "smiles" for entry in entries)
            else "diverse_scaffold_and_fingerprint",
        }
    save_json(run / "discovery-report.json", {"truncated": truncated, "counts": {k: len(v) for k, v in result.items()},
                                              "diversity": diversity})
    need(all(result.values()), "No valid monomers on one or both sides; inspect discovery report")
    save_json(run / "monomers.json", result)
    return result


def build(run):
    run = Path(run)
    task = load_task(run)
    if (run / "candidates.json").exists():
        return candidates(run)
    monomers = read_json(run / "monomers.json")
    rows, rejected = {}, []
    limited = False
    pairs = list(product(monomers["a"], monomers["b"]))
    # Stable hashed ordering avoids bias toward the first supplied name when a cap truncates a large pool.
    pairs.sort(key=lambda pair: digest([pair[0]["id"], pair[1]["id"]]))
    for a, b in pairs:
        try:
            products, truncated = construct(a["smiles"], b["smiles"], task["model"]["max_products_per_pair"])
            limited |= truncated
        except ValueError as error:
            rejected.append({"a": a["id"], "b": b["id"], "reason": str(error)})
            continue
        for row in products:
            parent = {"a": a["id"], "b": b["id"], "a_smiles": a["smiles"], "b_smiles": b["smiles"],
                      "attachment_maps": row["attachment_maps"]}
            if row["id"] in rows:
                rows[row["id"]]["parents"].append(parent)
            elif len(rows) < task["budget"]["max_candidates"]:
                row["parents"] = [parent]
                rows[row["id"]] = row
            else:
                limited = True
    need(bool(rows), "No valid products")
    values = sorted(rows.values(), key=lambda r: r["id"])
    # Group by connected components of shared B scaffolds (A if B is fixed).
    b_scaffolds = {scaffold(p["b_smiles"]) for row in values for p in row["parents"]}
    axis = "b" if len(b_scaffolds) > 1 else "a"
    groups = {r["id"]: {scaffold(p[axis + "_smiles"]) for p in r["parents"]} for r in values}
    for row in values:
        group = set(groups[row["id"]])
        while True:
            expanded = group | set().union(*(g for g in groups.values() if g & group))
            if expanded == group:
                break
            group = expanded
        row["cv_group"] = "G-" + digest(sorted(group))[:16]
        row["cv_scope"] = "held_out_" + axis + "_scaffolds_other_component_may_be_shared"
    save_json(run / "build-rejections.json", rejected)
    save_json(run / "build-report.json", {"candidate_count": len(values), "pairs_considered": len(pairs), "truncated": limited,
                                         "cv_axis": axis, "groups": len({r['cv_group'] for r in values})})
    save_json(run / "candidates.json", values)
    state = state_load(run)
    state["candidates_digest"] = digest(values)
    state["stage"] = "constructed"
    state_save(run, state)
    return values


def candidates(run):
    values = read_json(Path(run) / "candidates.json")
    need(digest(values) == state_load(run).get("candidates_digest"), "Candidate file changed; new run required")
    return values


def gjf(identifier, molecule, quantum, resources):
    lines = [f"%nprocshared={resources['cores']}", f"%mem={resources['memory_gb']}GB", f"%chk={identifier}.chk",
             route(quantum), "", identifier, "", "0 1"]
    for atom, xyz in zip(molecule.GetAtoms(), molecule.GetConformer().GetPositions()):
        lines.append(f"{atom.GetSymbol():<3} {xyz[0]: .8f} {xyz[1]: .8f} {xyz[2]: .8f}")
    return "\n".join(lines) + "\n\n"


def prepare(run):
    run = Path(run)
    task = load_task(run)
    values = candidates(run)
    state = state_load(run)
    geometry_rows = state.setdefault("geometries", {})
    for row in values:
        identifier = row["id"]
        if identifier in geometry_rows:
            continue
        try:
            mol, metadata = geometry(row["product_smiles"], task["model"]["num_conformers"], task["model"]["seed"])
            path = run / "structures" / f"{identifier}.mol"
            text = Chem.MolToMolBlock(mol)
            write_text(path, text)
            geometry_rows[identifier] = {"status": "ready", "path": str(path.relative_to(run)).replace("\\", "/"),
                                         "sha256": digest(text.encode()), **metadata}
            write_text(run / "inputs" / f"{identifier}.gjf", gjf(identifier, mol, task["quantum"], {"cores": 1, "memory_gb": 2}))
        except ValueError as error:
            geometry_rows[identifier] = {"status": "rejected", "reason": str(error)}
        state_save(run, state)
    ready = [row for row in values if geometry_rows[row["id"]]["status"] == "ready"]
    if not state["baseline"]:
        state["baseline"] = diverse_initial(ready, task["screening"]["initial_samples"])
        state["branches"] = {name: {"rounds": [], "finished": False} for name in task["screening"]["algorithms"]}
        state["stage"] = "waiting_initial_dft"
    state_save(run, state)
    save_json(run / "geometry-report.json", geometry_rows)
    save_json(run / "initial-selection.json", state["baseline"])
    return {"status": state["stage"], "ready": len(ready), "initial": state["baseline"]}


def failed_ids(state, max_retries):
    """Candidates whose latest attempt failed terminally and cannot be restarted."""
    latest = {attempt["id"]: attempt for attempt in state["attempts"]}
    return {identifier for identifier, attempt in latest.items()
            if attempt["state"] == "rejected"
            and (attempt.get("reason") != "opt_step_limit" or attempt["attempt"] - 1 >= max_retries)}


def pending_ids(state, task):
    selected = set(state["baseline"])
    for branch in state["branches"].values():
        for batch in branch["rounds"]:
            selected.update(row["id"] for row in batch["batch"])
    return sorted(selected - state["labels"].keys() - failed_ids(state, task["budget"]["max_retries_per_molecule"]))


def get_molecule(run, state, identifier):
    record = state["geometries"][identifier]
    content = (Path(run) / record["path"]).read_bytes()
    need(digest(content) == record["sha256"], "Geometry changed: " + identifier)
    mol = Chem.MolFromMolBlock(content.decode(), removeHs=False)
    need(mol is not None, "Invalid geometry: " + identifier)
    return mol


def submit(run, environment, executor_factory=Executor):
    run = Path(run)
    task = load_task(run)
    need(task["execution"]["mode"] == "execute", "Task execution.mode is prepare_only; set execute to authorize computation")
    env = load_environment(environment)
    executor = executor_factory(env)
    executor.doctor()
    state = state_load(run)
    need(state["baseline"], "Run prepare before submitting")
    env_hash = digest(env)
    need(state.get("environment_digest", env_hash) == env_hash, "Environment changed; reconcile existing run before changing target")
    state["environment_digest"] = env_hash
    # Only store references to credentials, never credential contents.
    save_json(run / "environment.json", env)
    state_save(run, state)
    active = [a for a in state["attempts"] if a["state"] in {"submitting", "submission_unknown", "queued", "running"}]
    need(not any(a["state"] in {"submitting", "submission_unknown"} for a in active), "submission_unknown: reconcile before any new submissions")
    attempted = {a["id"] for a in state["attempts"]}
    todo = [i for i in pending_ids(state, task) if i not in attempted]
    remaining = task["budget"]["max_job_submissions"] - len(state["attempts"])
    need(len(todo) <= remaining, "budget_exhausted: insufficient remaining submissions for this synchronized batch")
    manifest = read_json(run / "manifest.json")
    count = 0
    for identifier in todo:
        if len(active) >= task["budget"]["max_concurrent_jobs"]:
            break
        mol = get_molecule(run, state, identifier)
        local = run / "jobs" / identifier / "attempt_001"
        local.mkdir(parents=True, exist_ok=True)
        text = gjf(identifier, mol, task["quantum"], env["resources"])
        write_text(local / f"{identifier}.gjf", text)
        target = executor.target_dir(manifest["run_id"], identifier, 1)
        attempt = {"id": identifier, "attempt": 1, "state": "submitting", "target_dir": target,
                   "local_dir": str(local.relative_to(run)).replace("\\", "/"), "input_digest": digest(text.encode()),
                   "protocol_id": digest(task["quantum"]), "submitted_at": now(), "scheduler_id": None}
        state["attempts"].append(attempt)
        state_save(run, state)  # Reservation persisted before calling external submission.
        try:
            attempt.update(executor.launch(local, target, identifier))
        except Exception as error:
            attempt["state"], attempt["error"] = "submission_unknown", str(error)
            state_save(run, state)
            raise
        state_save(run, state)
        if attempt["state"] in {"queued", "running"}:
            active.append(attempt)
        count += 1
    return {"submitted": count, "active": len(active), "pending": len(todo)-count}


def collect(run, executor_factory=Executor):
    run = Path(run)
    task = load_task(run)
    state = state_load(run)
    env = read_json(run / "environment.json")
    executor = executor_factory(env)
    for attempt in state["attempts"]:
        if attempt["state"] in {"accepted", "rejected", "submission_unknown", "submitting"}:
            continue
        identifier = attempt["id"]
        local = run / attempt["local_dir"]
        need(digest((local / f"{identifier}.gjf").read_bytes()) == attempt["input_digest"], "Gaussian input changed")
        if not executor.retrieve(attempt["target_dir"], local, identifier):
            if attempt["state"] == "finished" or attempt.get("scheduler_id") and executor.closed(attempt["scheduler_id"]):
                attempt.update(state="rejected", reason="output_missing_after_completion")
            continue
        content = (local / f"{identifier}.out").read_bytes()
        mol = get_molecule(run, state, identifier)
        status, detail = parse(content.decode(errors="replace"), identifier, mol.GetNumAtoms(),
                               expected_route=route(task["quantum"]), expected_elements=[a.GetAtomicNum() for a in mol.GetAtoms()])
        closed = attempt["state"] == "finished" or bool(attempt.get("scheduler_id")) and executor.closed(attempt["scheduler_id"])
        if not closed:
            continue
        attempt.update(log_digest=digest(content), reason=status)
        if status == "accepted":
            label = {"id": identifier, "protocol_id": attempt["protocol_id"], "attempt": attempt["attempt"],
                     "log": str((local / f"{identifier}.out").relative_to(run)).replace("\\", "/"),
                     "log_digest": digest(content), "minimum_verified": False, **detail}
            need(identifier not in state["labels"] or abs(state["labels"][identifier]["gap_ev"]-label["gap_ev"]) < 1e-8,
                 "Conflicting labels")
            state["labels"][identifier] = label
            attempt["state"] = "accepted"
        else:
            attempt["state"] = "rejected"
    state_save(run, state)
    return {"accepted": len(state["labels"]), "pending": pending_ids(state, task),
            "rejected": [{"id": a["id"], "reason": a.get("reason")} for a in state["attempts"] if a["state"] == "rejected"]}


def advance(run):
    run = Path(run)
    task = load_task(run)
    state = state_load(run)
    need(state["baseline"], "Run prepare first")
    pending = pending_ids(state, task)
    if pending:
        return {"status": "waiting_for_dft", "pending": pending}
    failed = failed_ids(state, task["budget"]["max_retries_per_molecule"])
    rows = [r for r in candidates(run)
            if state["geometries"][r["id"]]["status"] == "ready" and r["id"] not in failed]
    for name, branch in state["branches"].items():
        if branch["finished"]:
            continue
        owned = set(state["baseline"]) | {r["id"] for batch in branch["rounds"] for r in batch["batch"]}
        labels = {i: state["labels"][i] for i in owned if i in state["labels"]}
        predictions, metrics = train_predict(rows, labels, name)
        final = len(branch["rounds"]) >= task["screening"]["max_rounds"] or not predictions
        index = len(branch["rounds"]) + 1
        folder = run / "branches" / name / ("final" if final else f"round_{index:03}")
        save_json(folder / "metrics.json", metrics)
        save_json(folder / "predictions.json", predictions)
        save_json(folder / "training-labels.json", labels)
        if final:
            branch["finished"] = True
        else:
            batch = predictions[:task["screening"]["batch_size"]]
            branch["rounds"].append({"index": index, "batch": batch, "training_ids": sorted(labels)})
            save_json(folder / "batch.json", batch)
    state["stage"] = "complete" if all(b["finished"] for b in state["branches"].values()) else "waiting_round_dft"
    state_save(run, state)
    return {"status": state["stage"], "pending": pending_ids(state, task)}


def restart(run, executor_factory=Executor):
    """Only restart a closed optimization with a verified progressing geometry."""
    run = Path(run)
    task, state = load_task(run), state_load(run)
    need(task["execution"]["mode"] == "execute", "Task execution.mode is prepare_only; set execute to authorize computation")
    env = read_json(run / "environment.json")
    executor = executor_factory(env)
    need(not any(a["state"] in {"submitting", "submission_unknown"} for a in state["attempts"]), "Reconcile unknown submission first")
    latest = {a["id"]: a for a in state["attempts"]}
    active = sum(a["state"] in {"queued", "running"} for a in state["attempts"])
    max_retries = task["budget"]["max_retries_per_molecule"]
    restarted = []
    for identifier, previous in latest.items():
        if previous["state"] != "rejected" or previous.get("reason") != "opt_step_limit":
            continue
        if previous["attempt"] - 1 >= max_retries:
            continue
        if active >= task["budget"]["max_concurrent_jobs"]:
            break
        number = previous["attempt"] + 1
        need(len(state["attempts"]) < task["budget"]["max_job_submissions"], "Retry would exceed total job budget")
        mol = get_molecule(run, state, identifier)
        log = (run / previous["local_dir"] / f"{identifier}.out").read_bytes()
        need(digest(log) == previous["log_digest"], "Previous log changed")
        status, detail = parse(log.decode(errors="replace"), identifier, mol.GetNumAtoms(), recover=True,
                               expected_route=route(task["quantum"]), expected_elements=[a.GetAtomicNum() for a in mol.GetAtoms()])
        if status != "opt_step_limit" or not detail.get("coordinates"):
            previous.update(reason="optimization_restart_frame_missing", previous_reason="opt_step_limit")
            state_save(run, state)
            continue
        coords = detail["coordinates"]
        for old in state["attempts"]:
            if old["id"] != identifier:
                continue
            old_input = (run / old["local_dir"] / f"{identifier}.gjf").read_bytes()
            need(digest(old_input) == old["input_digest"], "Archived input changed")
            coordinate_lines = old_input.decode().split("\n0 1\n", 1)[1].strip().splitlines()
            old_coords = [(Chem.GetPeriodicTable().GetAtomicNumber(line.split()[0]), *map(float, line.split()[1:])) for line in coordinate_lines]
            need(not same_geometry(old_coords, coords, tolerance=1e-4), "Restart repeats a prior geometry")
        for i, (_, x, y, z) in enumerate(coords):
            mol.GetConformer().SetAtomPosition(i, (x, y, z))
        local = run / "jobs" / identifier / f"attempt_{number:03}"
        local.mkdir(parents=True, exist_ok=False)
        text = gjf(identifier, mol, task["quantum"], env["resources"])
        write_text(local / f"{identifier}.gjf", text)
        target = executor.target_dir(read_json(run / "manifest.json")["run_id"], identifier, number)
        attempt = {"id": identifier, "attempt": number, "state": "submitting", "target_dir": target,
                   "local_dir": str(local.relative_to(run)).replace("\\", "/"), "input_digest": digest(text.encode()),
                   "protocol_id": digest(task["quantum"]), "submitted_at": now(), "scheduler_id": None}
        state["attempts"].append(attempt)
        state_save(run, state)
        try:
            attempt.update(executor.launch(local, target, identifier))
        except Exception as error:
            attempt.update(state="submission_unknown", error=str(error))
            state_save(run, state)
            raise
        state_save(run, state)
        if attempt["state"] in {"queued", "running"}:
            active += 1
        restarted.append(identifier)
    return {"restarted": restarted}


def reconcile(run, identifier, scheduler_id):
    state = state_load(run)
    attempts = [a for a in state["attempts"] if a["id"] == identifier]
    need(attempts, "No attempt found")
    attempt = attempts[-1]
    need(attempt["state"] in {"submitting", "submission_unknown"}, "Attempt does not need reconciliation")
    import re
    need(re.fullmatch(r"\d+(?:\.[A-Za-z0-9_.-]+)?", scheduler_id), "Invalid scheduler ID")
    executor = Executor(read_json(Path(run) / "environment.json"))
    need(executor.scheduler != "none", "Direct execution unknown: inspect output and process manually; no automatic resubmission")
    executor.closed(scheduler_id)  # Verify scheduler can be queried before accepting the user's mapping.
    attempt.update(scheduler_id=scheduler_id, state="queued", reconciliation="user_supplied_job_id")
    state_save(run, state)
    return {"reconciled": identifier, "scheduler_id": scheduler_id}


def report(run):
    run = Path(run)
    task = load_task(run)
    state = state_load(run)
    rows = sorted(state["labels"].values(), key=lambda r: (r["gap_ev"], r["id"]))
    save_csv(run / "labels.csv", rows, ["id", "homo_hartree", "lumo_hartree", "gap_ev", "protocol_id", "minimum_verified", "log", "log_digest"])
    summaries = []
    for name, branch in state["branches"].items():
        for batch in branch["rounds"]:
            observed = [r for r in batch["batch"] if r["id"] in state["labels"]]
            summaries.append({"algorithm": name, "round": batch["index"], "selected": len(batch["batch"]), "accepted": len(observed),
                              "mae_ev": sum(abs(r["predicted_gap_ev"] - state["labels"][r["id"]]["gap_ev"]) for r in observed) / len(observed) if observed else None,
                              "lowest_gap_ev": min((state["labels"][r["id"]]["gap_ev"] for r in observed), default=None)})
    save_json(run / "round-comparison.json", summaries)
    rejected = [attempt for attempt in state["attempts"] if attempt["state"] == "rejected"]
    lines = ["# Organic electrode screening", "", f"Stage: {state['stage']}",
             f"Accepted DFT labels: {len(rows)}", f"Submission attempts: {len(state['attempts'])}",
             f"Rejected attempts: {len(rejected)}",
             f"Algorithms: {', '.join(task['screening']['algorithms'])}", "",
             "Finite AB models with NH/CH caps. Orbital gap is not a polymer band gap or measured electrode performance.",
             "Frequency minima have not been verified. Predictions and measured labels are stored separately.", "",
             "| ID | DFT gap (eV) |", "| --- | --- |"]
    lines += [f"| {r['id']} | {r['gap_ev']:.6f} |" for r in rows]
    if rejected:
        lines += ["", "## Rejected attempts", "", "| ID | Attempt | Reason |", "| --- | --- | --- |"]
        lines += [f"| {a['id']} | {a['attempt']} | {a.get('reason', 'unknown')} |" for a in rejected]
    write_text(run / "report.md", "\n".join(lines) + "\n")
    return {"status": state["stage"], "labels": len(rows), "report": str(run / "report.md")}
