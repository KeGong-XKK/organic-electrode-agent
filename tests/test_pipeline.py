import hashlib
import shutil
from pathlib import Path

import pytest

from organic_electrode import workflow as w
from organic_electrode.common import save_json, read_json
from organic_electrode.config import route
from test_parser import gaussian_log


class SimulatedExecutor:
    """Explicit test double, never exposed as a production quantum provider."""
    launches = []
    def __init__(self, env):
        self.env = env
    def doctor(self):
        return {"status": "test_simulation"}
    def target_dir(self, run_id, identifier, attempt):
        return str(Path(self.env["work_dir"]) / identifier / str(attempt))
    def launch(self, local, target, identifier):
        self.launches.append(identifier)
        text = (Path(local)/f"{identifier}.gjf").read_text()
        qroute = next(line for line in text.splitlines() if line.startswith("#"))
        from rdkit import Chem
        coords = [line.split() for line in text.split("\n0 1\n")[1].strip().splitlines()]
        elements = [Chem.GetPeriodicTable().GetAtomicNumber(line[0]) for line in coords]
        positions = [tuple(map(float,line[1:])) for line in coords]
        gap = 1+int(hashlib.sha256(identifier.encode()).hexdigest()[:4],16)/65536
        output = gaussian_log(identifier, elements, positions, gap=gap, route=qroute)
        Path(target).mkdir(parents=True,exist_ok=True)
        (Path(target)/f"{identifier}.out").write_text(output)
        return {"state":"finished", "scheduler_id":None, "returncode":0}
    def retrieve(self,target,local,identifier):
        shutil.copyfile(Path(target)/f"{identifier}.out",Path(local)/f"{identifier}.out")
        return True


def setup_run(tmp_path,task):
    task_path=tmp_path/'task.json';save_json(task_path,task)
    run=tmp_path/'run with spaces'
    w.plan(task_path,run);w.discover(run);w.build(run);w.prepare(run)
    env={"configured":True,"target":"local_computer","connection":{"method":"local"},
         "scheduler":{"kind":"none"},"resources":{"cores":1,"memory_gb":2},
         "gaussian":{"executable":"test-double"},"work_dir":str(tmp_path/'work'),"scratch_dir":str(tmp_path/'scratch')}
    env_path=tmp_path/'env.json';save_json(env_path,env)
    return run,env_path


def test_full_four_branch_loop_and_resume(tmp_path,task,fast_trees):
    run,env=setup_run(tmp_path,task)
    SimulatedExecutor.launches=[]
    for _ in range(6):
        w.submit(run,env,SimulatedExecutor)
        w.collect(run,SimulatedExecutor)
        result=w.advance(run)
        if result['status']=='complete':break
    assert result['status']=='complete'
    state=w.state_load(run)
    assert len(state['branches'])==4
    assert len(SimulatedExecutor.launches)==len(set(SimulatedExecutor.launches))
    for branch in state['branches'].values():
        owned=set(state['baseline'])
        for batch in branch['rounds']:
            assert set(batch['training_ids'])==owned
            owned.update(r['id'] for r in batch['batch'])
    count=len(SimulatedExecutor.launches)
    w.submit(run,env,SimulatedExecutor);w.advance(run);w.report(run)
    assert len(SimulatedExecutor.launches)==count
    assert (run/'labels.csv').exists()
    comparison=read_json(run/'round-comparison.json')
    assert comparison['failure_policy']=='global_shared_infeasible'
    assert comparison['global_cost']['unique_attempts']==count
    assert comparison['global_cost']['accepted_unique']==len(state['labels'])
    assert comparison['global_cost']['failed_unique']==0
    assert len(comparison['branch_cost'])==4
    assert all({'logical_queries','failed_owned','shared_labels_used'} <= set(row) for row in comparison['branch_cost'])
    assert 'Failure policy: global_shared_infeasible' in (run/'report.md').read_text(encoding='utf-8')


def test_unknown_submission_blocks_retry(tmp_path,task):
    run,env=setup_run(tmp_path,task)
    class Timeout(SimulatedExecutor):
        def launch(self,*args):raise TimeoutError('uncertain external submission')
    with pytest.raises(TimeoutError):w.submit(run,env,Timeout)
    state=w.state_load(run)
    assert state['attempts'][0]['state']=='submission_unknown'
    with pytest.raises(ValueError,match='reconcile'):w.submit(run,env,SimulatedExecutor)


def test_prepare_only_task_blocks_submit(tmp_path,task):
    task["execution"]["mode"]="prepare_only"
    run,env=setup_run(tmp_path,task)
    with pytest.raises(ValueError,match="execution.mode is prepare_only"):
        w.submit(run,env,SimulatedExecutor)


def test_pending_helpers_treat_terminal_failures_as_finished(tmp_path,task):
    state={"baseline":["a","b","c"],"branches":{},"labels":{"a":{"gap_ev":1.0}},
           "attempts":[
               {"id":"a","attempt":1,"state":"accepted"},
               {"id":"b","attempt":1,"state":"rejected","reason":"gaussian_error"},
               {"id":"c","attempt":1,"state":"rejected","reason":"opt_step_limit"},
           ]}
    assert w.failed_ids(state,2)=={"b"}
    assert w.pending_ids(state,task)==["c"]
    task["budget"]["max_retries_per_molecule"]=0
    assert w.failed_ids(state,0)=={"b","c"}
    assert w.pending_ids(state,task)==[]


def test_terminal_failure_does_not_block_active_learning(tmp_path,task,fast_trees):
    task["budget"]["max_retries_per_molecule"]=0
    run,env=setup_run(tmp_path,task)
    w.submit(run,env,SimulatedExecutor);w.collect(run,SimulatedExecutor)
    first=w.advance(run)
    assert first["status"]=="waiting_round_dft"
    state=w.state_load(run)
    bad=sorted({row["id"] for branch in state["branches"].values() for row in branch["rounds"][0]["batch"]})[0]
    class OneFails(SimulatedExecutor):
        def launch(self,local,target,identifier):
            result=super().launch(local,target,identifier)
            if identifier==bad:
                path=Path(target)/f"{identifier}.out"
                path.write_text(path.read_text().replace("#p B3LYP","#p HF",1))
            return result
    result={"status":"waiting_round_dft"}
    for _ in range(6):
        w.submit(run,env,OneFails);w.collect(run,OneFails)
        result=w.advance(run)
        if result["status"]=="complete":break
    assert result["status"]=="complete"
    state=w.state_load(run)
    assert bad not in state["labels"]
    assert any(a["id"]==bad and a["state"]=="rejected" for a in state["attempts"])
    report=w.report(run)
    assert "Rejected attempts: 1" in (run/"report.md").read_text(encoding="utf-8")


def test_step_limit_restart_recovers_geometry_and_finishes(tmp_path,task):
    task["budget"]["max_retries_per_molecule"]=2
    run,env=setup_run(tmp_path,task)
    bad=w.state_load(run)["baseline"][0]
    class StepLimitOnce(SimulatedExecutor):
        seen=set()
        def launch(self,local,target,identifier):
            if identifier==bad and identifier not in self.seen:
                self.seen.add(identifier)
                from rdkit import Chem
                text=(Path(local)/f"{identifier}.gjf").read_text()
                qroute=next(line for line in text.splitlines() if line.startswith("#"))
                rows=[line.split() for line in text.split("\n0 1\n")[1].strip().splitlines()]
                elements=[Chem.GetPeriodicTable().GetAtomicNumber(row[0]) for row in rows]
                positions=[list(map(float,row[1:])) for row in rows]
                positions[0][0]+=0.20  # A progressing geometry distinct from the input frame.
                output=gaussian_log(identifier,elements,[tuple(p) for p in positions],gap=1.4,route=qroute,completed=False)
                Path(target).mkdir(parents=True,exist_ok=True)
                (Path(target)/f"{identifier}.out").write_text(output)
                return {"state":"finished","scheduler_id":None,"returncode":1}
            return super().launch(local,target,identifier)
    w.submit(run,env,StepLimitOnce)
    w.collect(run,StepLimitOnce)
    state=w.state_load(run)
    failed=[a for a in state["attempts"] if a["id"]==bad][-1]
    assert failed["state"]=="rejected" and failed["reason"]=="opt_step_limit"
    assert bad not in state["labels"]
    restarted=w.restart(run,StepLimitOnce)
    assert restarted["restarted"]==[bad]
    w.collect(run,StepLimitOnce)
    state=w.state_load(run)
    attempts=[a for a in state["attempts"] if a["id"]==bad]
    assert [a["attempt"] for a in attempts]==[1,2]
    assert attempts[-1]["state"]=="accepted"
    assert bad in state["labels"]
    result=w.advance(run)
    assert result["status"]=="waiting_round_dft"


def test_two_runs_with_same_task_get_distinct_instance_ids(tmp_path, task):
    path = tmp_path / "task.json"
    save_json(path, task)
    run_a, run_b = tmp_path / "run_a", tmp_path / "run_b"
    w.plan(path, run_a)
    w.plan(path, run_b)
    a, b = read_json(run_a / "manifest.json"), read_json(run_b / "manifest.json")
    assert a["run_id"] != b["run_id"]
    assert a["task_digest"] == b["task_digest"]


def test_plan_allows_execution_mode_transition_same_directory(tmp_path, task):
    task["execution"]["mode"] = "prepare_only"
    path = tmp_path / "task.json"
    save_json(path, task)
    run = tmp_path / "run"
    w.plan(path, run)
    task["execution"]["mode"] = "execute"
    save_json(path, task)
    result = w.plan(path, run)
    assert result["status"] == "execution_updated"
    assert read_json(run / "resolved-task.json")["execution"]["mode"] == "execute"
    history = read_json(run / "manifest.json")["authorization_history"]
    assert history[-1]["from"] == "prepare_only" and history[-1]["to"] == "execute"
    task["quantum"]["method"] = "PBE0"
    save_json(path, task)
    with pytest.raises(ValueError, match="different task"):
        w.plan(path, run)


def test_initial_set_replenishes_after_terminal_failure(tmp_path, task):
    task["budget"]["max_retries_per_molecule"] = 0
    run, env = setup_run(tmp_path, task)
    state = w.state_load(run)
    before = list(state["baseline"])
    bad = before[0]

    class OneFails(SimulatedExecutor):
        def launch(self, local, target, identifier):
            result = super().launch(local, target, identifier)
            if identifier == bad:
                path = Path(target) / f"{identifier}.out"
                path.write_text(path.read_text().replace("#p B3LYP", "#p HF", 1))
            return result

    w.submit(run, env, OneFails)
    w.collect(run, OneFails)
    result = w.advance(run)
    assert result["status"] == "waiting_for_dft"
    assert result.get("replenished")
    state = w.state_load(run)
    assert len(state["baseline"]) == 11
    assert set(before) <= set(state["baseline"])
    assert state["baseline"][-1] not in before
    assert state["baseline_history"][-1]["reason"] == "replenish_after_terminal_failure"


def test_build_report_records_merged_duplicate_products(tmp_path, task):
    task["components"]["a"].update(input={"mode": "smiles", "value": "O1C(=O)c2ccc3c4c(ccc(c24)C1=O)C(=O)OC3=O"}, max_candidates=1)
    isomers = ["Nc1ccccc1N", "Nc1cccc(N)c1", "Nc1ccc(N)cc1"]
    task["components"]["b"].update(input={"mode": "list", "items": [{"mode": "smiles", "value": value} for value in isomers]}, max_candidates=3)
    task["budget"]["max_candidates"] = 10
    path = tmp_path / "task.json"
    save_json(path, task)
    run = tmp_path / "run"
    w.plan(path, run)
    w.discover(run)
    w.build(run)
    report = read_json(run / "build-report.json")
    assert report["candidate_count"] == len(read_json(run / "candidates.json"))
    assert report["funnel"]["merged_duplicate_products"] > 0
    assert report["template_id"] == "dianhydride-diamine-imidization-v1"


def test_plan_build_prepare_with_amide_template(tmp_path, task):
    from rdkit import Chem
    task["reaction_template"] = "diacid-diamine-amide-v1"
    task["components"]["a"].update(role="diacid", input={"mode": "smiles", "value": "O=C(O)CCC(=O)O"}, max_candidates=1)
    task["components"]["b"].update(role="diamine", max_candidates=12)
    task["model"]["template"] = "ab-amide-open-v1"
    task["model"]["num_conformers"] = 1
    task["resolution"]["explicit_overrides"] = {
        "reaction_template": "diacid-diamine-amide-v1", "model.template": "ab-amide-open-v1"}
    task["budget"].update(max_candidates=12, max_job_submissions=20)
    task["screening"].update(initial_samples=10, batch_size=2, max_rounds=1)
    path = tmp_path / "task.json"
    save_json(path, task)
    run = tmp_path / "run"
    w.plan(path, run)
    w.discover(run)
    candidates = w.build(run)
    result = w.prepare(run)
    assert len(candidates) >= 10
    assert all(row["template_id"] == "diacid-diamine-amide-v1" and row["model"] == "ab-amide-open-v1" for row in candidates)
    assert result["status"] == "waiting_initial_dft"
    manifest = read_json(run / "manifest.json")
    assert manifest["template_id"] == "diacid-diamine-amide-v1"
    assert manifest["connection_source"] == "user_specified"
    report = read_json(run / "resolution-report.json")
    assert report["template"]["template_id"] == "diacid-diamine-amide-v1"


def test_prepare_adapts_auto_screening_sizes_to_actual_ready_candidates(tmp_path, task):
    from organic_electrode.common import adaptive_batch_size, adaptive_initial_size
    task["screening"].pop("initial_samples")
    task["screening"].pop("batch_size")
    task["budget"]["max_candidates"] = 30
    run, _ = setup_run(tmp_path, task)
    state = w.state_load(run)
    ready = sum(1 for row in state["geometries"].values() if row["status"] == "ready")
    expected_initial = adaptive_initial_size(ready, task["budget"]["max_job_submissions"])
    expected_batch = adaptive_batch_size(ready)
    assert state["screening_effective"]["ready_candidates"] == ready
    assert state["screening_effective"]["initial_samples"] == expected_initial
    assert state["screening_effective"]["batch_size"] == expected_batch
    assert len(state["baseline"]) == expected_initial
    profile = read_json(run / "screening-report.json")
    assert profile["initial_samples"] == expected_initial
    assert profile["initial_samples_policy"] == "auto_from_candidate_count"
    assert profile["batch_size"] == expected_batch
