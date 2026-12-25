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


def test_failure_policy_default_and_validation():
    task, _ = resolve(base_task())
    assert task["screening"]["failure_policy"] == "global_shared_infeasible"
    bad = base_task()
    bad["screening"]["failure_policy"] = "branch_local"
    with pytest.raises(WorkflowError, match="failure_policy"):
        resolve(bad)


def _write_custom_template(tmp_path, data, name="custom.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _amide_definition():
    from organic_electrode import templates as T
    return copy.deepcopy(T.registry()["diacid-diamine-amide-v1"]["definition"])


def test_explicit_template_resolves_roles_and_model():
    task = base_task()
    task["reaction_template"] = "diacid-diamine-amide-v1"
    task["components"]["a"].update(role="diacid", input={"mode": "smiles", "value": "O=C(O)CCC(=O)O"})
    task["components"]["b"]["role"] = "diamine"
    resolved, origins = resolve(task)
    assert resolved["model"]["template"] == "ab-amide-open-v1"
    assert resolved["resolved_template"]["source"].startswith("builtin:")
    bad = base_task()
    bad["reaction_template"] = "diacid-diamine-amide-v1"
    with pytest.raises(WorkflowError, match="role must be"):
        resolve(bad)


def test_template_files_load_auto_and_duplicate_rejection(tmp_path):
    data = _amide_definition()
    data["template_id"] = "custom-amide-v1"
    data["model_id"] = "ab-custom-amide"
    data["roles"]["a"]["label"] = "custom_acid"
    data["roles"]["b"]["label"] = "custom_amine"
    _write_custom_template(tmp_path, data)
    task = base_task()
    task["template_files"] = ["custom.json"]
    task["components"]["a"].update(role="custom_acid", input={"mode": "smiles", "value": "O=C(O)CCC(=O)O"})
    task["components"]["b"].update(role="custom_amine", input={"mode": "smiles", "value": "NCCN"})
    resolved, _ = resolve(task, base_dir=tmp_path)
    assert resolved["reaction_template"] == "custom-amide-v1"
    assert resolved["model"]["template"] == "ab-custom-amide"
    assert resolved["resolved_template"]["source"] == "file:custom.json"

    conflict = _amide_definition()
    conflict["template_id"] = "diacid-diamine-amide-v1"
    _write_custom_template(tmp_path, conflict, "conflict.json")
    with pytest.raises(WorkflowError, match="Duplicate template_id"):
        resolve(dict(base_task(), template_files=["conflict.json"]), base_dir=tmp_path)

    ambiguous = _amide_definition()
    ambiguous["template_id"] = "amide-alt-v1"
    ambiguous["model_id"] = "ab-amide-alt"
    _write_custom_template(tmp_path, ambiguous, "alt.json")
    task = base_task()
    task["template_files"] = ["alt.json"]
    task["components"]["a"].update(role="diacid", input={"mode": "smiles", "value": "O=C(O)CCC(=O)O"})
    with pytest.raises(WorkflowError, match="Ambiguous"):
        resolve(task, base_dir=tmp_path)
    task["reaction_template"] = "amide-alt-v1"
    resolved, _ = resolve(task, base_dir=tmp_path)
    assert resolved["resolved_template"]["source"] == "file:alt.json"


def test_connection_source_validation_and_evidence():
    task = base_task()
    task["resolution"]["connection_source"] = "references"
    with pytest.raises(WorkflowError, match="requires non-empty references"):
        resolve(task)
    task["references"] = [{"id": "ref1", "kind": "doi", "value": "10.1000/example", "role": "main_text"}]
    task["resolution"]["evidence"] = [{"kind": "literature", "source_id": "ref1", "pdf_page": 2, "note": "amide linkage"}]
    resolved, _ = resolve(task)
    assert resolved["resolution"]["connection_source"] == "references"

    task = base_task()
    task["resolution"]["connection_source"] = "web_search"
    with pytest.raises(WorkflowError, match="web evidence"):
        resolve(task)
    task["resolution"]["evidence"] = [{"kind": "web", "query": "polyimide end group capping finite model",
                                       "url": "https://example.org/source", "note": "N-H capped models"}]
    resolved, _ = resolve(task)
    assert resolved["resolution"]["connection_source"] == "web_search"

    task = base_task()
    task["resolution"]["connection_source"] = "user_specified"
    with pytest.raises(WorkflowError, match="explicit reaction_template"):
        resolve(task)
    task["resolution"]["explicit_overrides"] = {"reaction_template": "dianhydride-diamine-imidization-v1"}
    resolved, _ = resolve(task)
    assert resolved["resolution"]["connection_source"] == "user_specified"

    task = base_task()
    task["resolution"]["connection_source"] = "guess"
    with pytest.raises(WorkflowError, match="Unsupported connection_source"):
        resolve(task)


def test_optimization_convergence_option_affects_route():
    task = base_task()
    task["quantum"] = {"method": "HF", "basis": "STO-3G", "dispersion": None, "solvation": None,
                       "charge": 0, "multiplicity": 1, "optimization_max_cycles": 20,
                       "optimization_convergence": "loose", "optimization_hessian": "initial",
                       "frequency": False}
    resolved, _ = resolve(task)
    assert "Opt=(MaxCycles=20,Loose,CalcFC)" in route(resolved["quantum"])
    bad = copy.deepcopy(task)
    bad["quantum"]["optimization_convergence"] = "ultra_loose"
    with pytest.raises(WorkflowError, match="optimization_convergence"):
        resolve(bad)


def test_gaussian_windows_file_args_environment_options(tmp_path):
    env = local_env()
    env["gaussian"] = {"executable": "F:/G09W/g09.exe", "wrapper": None,
                       "input_mode": "file_args", "executable_dir": "F:/G09W"}
    loaded = load_environment(write_env(tmp_path, env))
    assert loaded["gaussian"]["input_mode"] == "file_args"
    bad = copy.deepcopy(env)
    bad["gaussian"]["input_mode"] = "redirect"
    with pytest.raises(WorkflowError, match="input_mode"):
        load_environment(write_env(tmp_path, bad))


def test_active_learning_sizes_auto_from_candidate_count_and_explicit_policy():
    from organic_electrode.common import adaptive_initial_size, adaptive_batch_size
    task = base_task()
    task["screening"].pop("initial_samples")
    task["screening"].pop("batch_size")
    task["budget"].update(max_candidates=30, max_job_submissions=40)
    resolved, _ = resolve(task)
    assert resolved["screening"]["initial_samples"] == 12
    assert resolved["screening"]["initial_samples_policy"] == "auto_from_candidate_count"
    assert resolved["screening"]["batch_size"] == 3
    assert resolved["screening"]["batch_size_policy"] == "auto_from_candidate_count"
    explicit = resolve(base_task())[0]
    assert explicit["screening"]["initial_samples"] == 10
    assert explicit["screening"]["initial_samples_policy"] == "explicit"
    assert explicit["screening"]["batch_size"] == 1
    assert explicit["screening"]["batch_size_policy"] == "explicit"
    assert adaptive_initial_size(10, 20) == 10
    assert adaptive_initial_size(11, 20) == 10
    assert adaptive_initial_size(50, 100) == 20
    assert adaptive_initial_size(100, 100) == 40
    assert adaptive_initial_size(50, 10) == 10
    assert adaptive_batch_size(10) == 1
    assert adaptive_batch_size(50) == 5
    assert adaptive_batch_size(500) == 10
    small = base_task()
    small["screening"].pop("initial_samples")
    small["budget"]["max_candidates"] = 5
    with pytest.raises(WorkflowError, match="at least 10 candidate molecules"):
        resolve(small)
