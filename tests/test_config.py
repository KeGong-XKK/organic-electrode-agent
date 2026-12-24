import copy
import json

import pytest

from organic_electrode.chemistry import MODEL, REACTION
from organic_electrode.common import WorkflowError
from organic_electrode.config import ALGORITHMS, load_environment, resolve, route


def base_task():
    return {
        "schema_version": "0.2",
        "name": "minimal",
        "reaction_template": None,
        "components": {
            "a": {"role": "dianhydride", "input": {"mode": "smiles", "value": "O=C1OC(=O)c2cc3C(=O)OC(=O)c3cc12"}, "max_candidates": 1},
            "b": {"role": "diamine", "input": {"mode": "smiles", "value": "NCCN"}, "max_candidates": 1},
        },
        "model": None,
        "quantum": None,
        "budget": {"max_candidates": 10, "max_job_submissions": 10, "max_concurrent_jobs": 1, "max_retries_per_molecule": 0},
        "screening": {"initial_samples": 10, "batch_size": 1, "max_rounds": 1},
        "execution": {"mode": "prepare_only", "environment": None},
        "task_kind": "design_request",
        "resolution": {"mode": "auto", "allow_template_defaults": True, "explicit_overrides": {},
                       "on_ambiguity": "record_alternatives_and_ask"},
        "references": [],
    }


def test_auto_resolution_infers_unique_template_and_records_origins():
    task, origins = resolve(base_task())
    assert task["reaction_template"] == REACTION
    assert task["model"]["template"] == MODEL
    assert origins["reaction_template"].startswith("auto_inferred")
    assert origins["model.template"].startswith("auto_inferred")
    assert origins["quantum.method"] == "template_default"
    assert task["screening"]["algorithms"] == list(ALGORITHMS)
    assert task["quantum"]["frequency"] is False
    assert "SCRF=(SMD,Solvent=Water)" in route(task["quantum"])


def test_manual_mode_does_not_guess_missing_chemistry():
    task = base_task()
    task["resolution"]["mode"] = "manual"
    with pytest.raises(WorkflowError, match="Unresolved"):
        resolve(task)


def test_explicit_overrides_take_precedence_and_defaults_do_not_override_them():
    task = base_task()
    task["resolution"]["explicit_overrides"] = {
        "quantum.method": "PBE0",
        "quantum.solvation.solvent": "Acetonitrile",
    }
    resolved, origins = resolve(task)
    assert resolved["quantum"]["method"] == "PBE0"
    assert resolved["quantum"]["solvation"]["solvent"] == "Acetonitrile"
    assert "quantum.method" not in origins
    assert resolved["quantum"]["basis"] == "Def2SVP"


def test_algorithm_selection_is_validated():
    task = base_task()
    task["screening"]["algorithms"] = ["ridge"]
    assert resolve(task)[0]["screening"]["algorithms"] == ["ridge"]
    for bad in ([], ["unknown"], ["ridge", "ridge"]):
        task = base_task()
        task["screening"]["algorithms"] = bad
        with pytest.raises(WorkflowError):
            resolve(task)


def test_initial_samples_must_fit_job_budget():
    task = base_task()
    task["screening"]["initial_samples"] = 13
    task["budget"]["max_job_submissions"] = 12
    task["budget"]["max_candidates"] = 12
    with pytest.raises(WorkflowError, match="Initial set exceeds budget"):
        resolve(task)


def test_build_count_must_be_explicitly_specified():
    task = base_task()
    del task["budget"]["max_candidates"]
    with pytest.raises(WorkflowError, match="budget.max_candidates"):
        resolve(task)
    task = base_task()
    task["budget"] = None
    with pytest.raises(WorkflowError, match="how many molecules to build"):
        resolve(task)


def write_env(tmp_path, value):
    path = tmp_path / "env.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def local_env():
    return {
        "document_kind": "compute_environment", "schema_version": "0.2", "configured": True,
        "target": "local_computer", "connection": {"method": "local"}, "scheduler": {"kind": "none"},
        "gaussian": {"executable": "/opt/g16/g16", "wrapper": None},
        "work_dir": "/tmp/work", "scratch_dir": "/tmp/scratch",
        "resources": {"cores": 4, "memory_gb": 8},
    }


def test_environment_requires_explicit_configured_target(tmp_path):
    env = local_env()
    assert load_environment(write_env(tmp_path, env))["target"] == "local_computer"

    unconfigured = copy.deepcopy(env)
    unconfigured["configured"] = False
    with pytest.raises(WorkflowError, match="unconfigured"):
        load_environment(write_env(tmp_path, unconfigured))

    conflict = copy.deepcopy(env)
    conflict["connection"]["method"] = "ssh"
    with pytest.raises(WorkflowError, match="Local computer"):
        load_environment(write_env(tmp_path, conflict))


def test_ssh_environment_rejects_credentials_and_interactive_auth(tmp_path):
    env = copy.deepcopy(local_env())
    env.update(target="remote_server",
               connection={"method": "ssh", "host_alias": "cluster", "authentication": "ssh_config",
                           "host_key_policy": "strict"},
               scheduler={"kind": "slurm"})
    assert load_environment(write_env(tmp_path, env))["connection"]["method"] == "ssh"

    for key, value in (("authentication", "interactive"), ("password", "secret")):
        bad = copy.deepcopy(env)
        bad["connection"][key] = value
        with pytest.raises(WorkflowError):
            load_environment(write_env(tmp_path, bad))
