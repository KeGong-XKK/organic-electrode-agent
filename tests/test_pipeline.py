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
