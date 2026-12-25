"""Resolve explicit choices and validated defaults without guessing chemistry."""
import copy
import re
from pathlib import Path

from . import templates as _templates
from .chemistry import MODEL, REACTION
from .common import adaptive_batch_size, adaptive_initial_size, need, read_json, digest

ALGORITHMS = ("ridge", "tanimoto_krr", "random_forest", "extra_trees")
QUANTUM = {"method": "B3LYP", "basis": "Def2SVP", "dispersion": "GD3BJ",
           "solvation": {"model": "SMD", "solvent": "Water"}, "charge": 0, "multiplicity": 1,
           "optimization_max_cycles": 200, "frequency": False}
MODEL_DEFAULT = {"template": MODEL, "stereochemistry": "preserve_and_flag_unspecified",
                 "max_products_per_pair": 32, "num_conformers": 10, "seed": 12020}
CONNECTION_SOURCES = ("user_specified", "references", "web_search", "template_default")


def integer(value, name, minimum=1):
    need(type(value) is int and value >= minimum, f"{name} must be an integer >= {minimum}")
    return value


def _load_registry(task, base_dir):
    files = task.get("template_files") or []
    need(isinstance(files, list), "template_files must be a list")
    base = Path(base_dir) if base_dir is not None else Path.cwd()
    user_files = []
    for index, relative in enumerate(files):
        need(isinstance(relative, str) and relative and not Path(relative).is_absolute(),
             f"template_files[{index}] must be a relative path")
        path = (base / relative).resolve()
        need(path.is_file(), f"Template file missing: {relative}")
        user_files.append((path, "file:" + relative))
    return _templates.registry(user_files)


def _validate_connection_resolution(task, resolution):
    source = resolution.setdefault("connection_source", None)
    model_field = task.get("model")
    explicit_connection = bool(task.get("reaction_template") or task.get("template_files")
                               or any(key.startswith("model.") or key == "reaction_template"
                                      for key in resolution.get("explicit_overrides", {}))
                               or (isinstance(model_field, dict) and model_field.get("template")))
    if source is None:
        source = "user_specified" if explicit_connection else "template_default"
        resolution["connection_source"] = source
    need(source in CONNECTION_SOURCES,
         f"Unsupported connection_source {source!r}; allowed: {list(CONNECTION_SOURCES)}")
    evidence = resolution.setdefault("evidence", [])
    need(isinstance(evidence, list), "resolution.evidence must be a list")
    for index, item in enumerate(evidence):
        need(isinstance(item, dict), f"resolution.evidence[{index}] must be an object")
        need(item.get("kind") in {"user", "literature", "web"},
             f"resolution.evidence[{index}].kind must be user, literature or web")
    if source == "user_specified":
        need(explicit_connection,
             "connection_source 'user_specified' requires an explicit reaction_template, template_files, model.template or override")
    elif source == "references":
        need(task.get("references"), "connection_source 'references' requires non-empty references")
        need(any(item.get("kind") == "literature" for item in evidence),
             "connection_source 'references' requires at least one literature evidence entry")
    elif source == "web_search":
        need(any(item.get("kind") == "web" and (item.get("url") or item.get("query")) for item in evidence),
             "connection_source 'web_search' requires at least one web evidence entry with url or query")


def resolve(task, base_dir=None):
    task = copy.deepcopy(task)
    need(isinstance(task, dict), "Task must be an object")
    need(task.get("schema_version") == "0.2", "Supported task schema_version is 0.2")
    allowed = {"schema_version", "name", "reaction_template", "components", "discovery", "model", "quantum",
               "budget", "screening", "execution", "task_kind", "resolution", "references", "template_files"}
    need(not task.keys() - allowed, f"Unknown task fields: {task.keys() - allowed}")
    resolution = task.get("resolution", {})
    need(isinstance(resolution, dict), "resolution must be an object")
    mode = resolution.get("mode", "manual")
    need(mode in {"manual", "auto", "literature", "hybrid"}, "Invalid resolution mode")
    need(isinstance(resolution.get("allow_template_defaults", False), bool), "allow_template_defaults must be boolean")
    overrides = resolution.get("explicit_overrides", {})
    need(isinstance(overrides, dict), "explicit_overrides must be an object")
    for path, value in overrides.items():
        target = task
        parts = path.split(".")
        need(parts[0] in {"model", "quantum", "reaction_template"}, "Unsupported override target")
        for part in parts[:-1]:
            if target.get(part) is None:
                target[part] = {}
            target = target[part]
        target[parts[-1]] = value
    origins = {}
    registry = _load_registry(task, base_dir)
    components = task.get("components")
    need(isinstance(components, dict) and set(components) == {"a", "b"}, "Exactly two components a and b required")
    for side in ("a", "b"):
        component = components[side]
        need(isinstance(component, dict), f"Component {side} must be an object")
        need(isinstance(component.get("role"), str) and component["role"], f"Component {side} must declare a role")
        integer(component.get("max_candidates"), "max_candidates")
        inp = component.get("input")
        need(isinstance(inp, dict), f"Component {side} input must be an object")
        entries = inp.get("items") if inp.get("mode") == "list" else [inp]
        need(isinstance(entries, list) and entries, "Empty component input")
        for entry in entries:
            need(entry.get("mode") in {"name", "smiles", "class", "cid"} and bool(entry.get("value")), "Invalid monomer input")
    _validate_connection_resolution(task, resolution)
    explicit_template = task.get("reaction_template")
    if explicit_template is not None:
        need(isinstance(explicit_template, str) and explicit_template in registry,
             f"Unsupported reaction_template {explicit_template!r}; known: {sorted(registry)}")
        template = registry[explicit_template]["definition"]
        task["reaction_template"] = template["template_id"]
    elif mode in {"auto", "hybrid"}:
        template = _templates.infer_template(components, registry)
        task["reaction_template"] = template["template_id"]
        origins["reaction_template"] = "auto_inferred_unique_supported_template"
    else:
        need(False, "Unresolved or unsupported reaction template")
    for side in ("a", "b"):
        expected = template["roles"][side]["label"]
        need(components[side]["role"] == expected,
             f"Component {side} role must be {expected!r} for template {template['template_id']}")
    entry = registry[template["template_id"]]
    task["resolved_template"] = {"definition": template, "source": entry["source"], "digest": entry["digest"]}
    model_default = dict(MODEL_DEFAULT, template=template["model_id"])
    defaults = resolution.get("allow_template_defaults", False)
    for key, baseline in (("model", model_default), ("quantum", QUANTUM)):
        specified = task.get(key) or {}
        need(isinstance(specified, dict), f"{key} must be an object")
        allowed_fields = set(baseline) | ({"optimization_convergence", "optimization_hessian"} if key == "quantum" else set())
        need(not specified.keys() - allowed_fields, f"Unknown {key} fields: {specified.keys() - allowed_fields}")
        if key == "model" and specified.get("template") is None and mode in {"auto", "hybrid"}:
            specified["template"] = template["model_id"]
            origins["model.template"] = "auto_inferred_unique_supported_template"
        for field, value in baseline.items():
            if field not in specified:
                need(defaults, f"Unresolved {key}.{field}; provide it or permit template defaults")
                specified[field] = copy.deepcopy(value)
                origins[f"{key}.{field}"] = "template_default"
        if key == "quantum" and specified.get("solvation") is not None:
            solvation = specified["solvation"]
            need(isinstance(solvation, dict), "quantum.solvation must be an object or null")
            for field, value in baseline["solvation"].items():
                if field not in solvation:
                    need(defaults, f"Unresolved quantum.solvation.{field}; provide it or permit template defaults")
                    solvation[field] = copy.deepcopy(value)
                    origins[f"quantum.solvation.{field}"] = "template_default"
        task[key] = specified
    need(task["model"]["template"] == template["model_id"],
         "Unsupported cap/topology model; no automatic substitution")
    need(task["model"]["stereochemistry"] == "preserve_and_flag_unspecified", "Unsupported stereo policy")
    for key in ("max_products_per_pair", "num_conformers"):
        integer(task["model"][key], key)
    integer(task["model"]["seed"], "seed", 0)
    need(task["model"]["seed"] < 2**31, "Seed must fit a signed 32-bit integer")
    q = task["quantum"]
    need(q["charge"] == 0 and q["multiplicity"] == 1, "Only neutral closed-shell singlets supported")
    need(q["frequency"] is False, "Frequency/Link1 execution is not supported; use optimization-only protocol")
    integer(q["optimization_max_cycles"], "optimization_max_cycles")
    for name in ("method", "basis"):
        need(isinstance(q[name], str) and re.fullmatch(r"[A-Za-z0-9+*(),_-]+", q[name]), f"Invalid {name}")
    need(q["dispersion"] in {None, "GD3BJ", "GD3"}, "Unsupported dispersion setting")
    need(q.get("optimization_convergence", "default") in {"default", "loose", "tight"},
         "Unsupported optimization_convergence; use default, loose or tight")
    need(q.get("optimization_hessian", "default") in {"default", "initial"},
         "Unsupported optimization_hessian; use default or initial")
    solvation = q["solvation"]
    if solvation is not None:
        need(solvation.get("model") in {"SMD", "PCM"} and re.fullmatch(r"[A-Za-z0-9_-]+", solvation.get("solvent", "")),
             "Invalid solvation model or solvent")
    screening = task.setdefault("screening", {})
    need(screening.get("mode", "active_learning") == "active_learning", "Only active learning workflow supported")
    algorithms = screening.setdefault("algorithms", list(ALGORITHMS))
    need(isinstance(algorithms, list) and algorithms and all(a in ALGORITHMS for a in algorithms), "Unsupported or empty algorithms")
    need(len(set(algorithms)) == len(algorithms), "Duplicate algorithms")
    screening.setdefault("mode", "active_learning")
    initial_raw = screening.setdefault("initial_samples", "auto")
    batch_raw = screening.setdefault("batch_size", "auto")
    integer(screening.setdefault("max_rounds", 20), "max_rounds")
    if initial_raw != "auto":
        integer(initial_raw, "initial_samples")
        need(initial_raw >= 10, "Active learning requires at least 10 initial labels")
    if batch_raw != "auto":
        integer(batch_raw, "batch_size")
    for key, value in (("objective", "minimize_gap"), ("acquisition", "lowest_predicted_gap"),
                       ("branch_policy", "independent_shared_dft"),
                       ("failure_policy", "global_shared_infeasible")):
        need(screening.setdefault(key, value) == value, f"Unsupported {key}")
    budget = task.get("budget")
    need(isinstance(budget, dict), "budget must be an object and specify how many molecules to build")
    for key in ("max_candidates", "max_job_submissions", "max_concurrent_jobs"):
        need(key in budget, f"budget.{key} is required; budget.max_candidates is the user-requested number of molecules to build")
        integer(budget[key], key)
    integer(budget.get("max_retries_per_molecule"), "max_retries_per_molecule", 0)
    if initial_raw == "auto":
        screening["initial_samples"] = adaptive_initial_size(budget["max_candidates"], budget["max_job_submissions"])
        screening["initial_samples_policy"] = "auto_from_candidate_count"
    else:
        screening["initial_samples"] = initial_raw
        screening["initial_samples_policy"] = "explicit"
        need(initial_raw <= min(budget["max_candidates"], budget["max_job_submissions"]), "Initial set exceeds budget")
    if batch_raw == "auto":
        screening["batch_size"] = adaptive_batch_size(budget["max_candidates"])
        screening["batch_size_policy"] = "auto_from_candidate_count"
    else:
        screening["batch_size"] = batch_raw
        screening["batch_size_policy"] = "explicit"
    need(budget["max_concurrent_jobs"] <= budget["max_job_submissions"], "Concurrency exceeds budget")
    discovery = task.setdefault("discovery", {})
    need(discovery.setdefault("provider", "pubchem") == "pubchem", "Unsupported source provider")
    integer(discovery.setdefault("max_requests", 100), "max_requests")
    integer(discovery.setdefault("max_retries", 3), "max_retries", 0)
    discovery.setdefault("use_cache", True)
    execution = task.setdefault("execution", {"mode": "prepare_only", "environment": None})
    need(execution["mode"] in {"prepare_only", "execute"}, "Invalid execution mode")
    task["task_kind"] = "design_request"
    return task, origins


def route(q):
    options = [f"MaxCycles={q['optimization_max_cycles']}"]
    convergence = q.get("optimization_convergence", "default")
    if convergence == "loose":
        options.append("Loose")
    elif convergence == "tight":
        options.append("Tight")
    if q.get("optimization_hessian", "default") == "initial":
        options.append("CalcFC")
    text = (f"#p {q['method']}/{q['basis']} "
            f"Opt=({','.join(options)}) SCF=(XQC,MaxCycle=512) Integral=UltraFine NoSymm")
    if q["dispersion"]:
        text += " EmpiricalDispersion=" + q["dispersion"]
    if q["solvation"]:
        text += f" SCRF=({q['solvation']['model']},Solvent={q['solvation']['solvent']})"
    return text


def load_environment(path):
    need(path is not None, "Choose local_computer or remote_server and supply --environment")
    env = read_json(path)
    need(isinstance(env, dict), "Environment must be an object")
    need(env.get("document_kind", "compute_environment") == "compute_environment", "Invalid environment document")
    need(env.get("schema_version", "0.2") == "0.2", "Supported environment schema_version is 0.2")
    need(env.get("configured") is True, "Environment is an unconfigured template")
    need(env.get("target") in {"local_computer", "remote_server"}, "Choose computation target")
    connection = env.get("connection")
    scheduler = env.get("scheduler")
    need(isinstance(connection, dict) and isinstance(scheduler, dict), "connection and scheduler must be objects")
    method = connection.get("method")
    if env["target"] == "local_computer":
        need(method == "local" and scheduler.get("kind") == "none", "Local computer requires local direct execution")
    else:
        need(method in {"ssh", "already_on_server"}, "Specify server connection method")
    need(scheduler.get("kind") in {"none", "pbs", "slurm"}, "Unknown scheduler")
    resources = env.get("resources")
    need(isinstance(resources, dict), "resources must be an object")
    for key in ("cores", "memory_gb"):
        integer(resources.get(key), key)
    need(isinstance(env.get("work_dir"), str) and env["work_dir"]
         and isinstance(env.get("scratch_dir"), str) and env["scratch_dir"], "work_dir and scratch_dir required")
    g = env.get("gaussian")
    need(isinstance(g, dict), "gaussian must be an object")
    need(bool(g.get("executable")) != bool(g.get("wrapper")), "Set exactly one Gaussian executable or wrapper")
    need(g.get("input_mode", "stdin") in {"stdin", "file_args"},
         "gaussian.input_mode must be 'stdin' or 'file_args'")
    if g.get("executable_dir") is not None:
        need(isinstance(g["executable_dir"], str) and g["executable_dir"]
             and "\n" not in g["executable_dir"] and "\r" not in g["executable_dir"],
             "Invalid gaussian.executable_dir")
    if method == "ssh":
        need(connection.get("authentication") in {"ssh_config", "agent"},
             "Use SSH config/agent authentication; interactive authentication must be established outside the agent")
        need(connection.get("host_key_policy") == "strict", "Strict SSH host verification required")
        need(connection.get("host_alias") or connection.get("host") and connection.get("user"),
             "SSH host/alias and user missing")
        need(not any(k in connection for k in ("password", "private_key", "passphrase")),
             "Do not store credentials in configuration")
        integer(connection.get("port", 22), "SSH port")
    for path_key in ("work_dir", "scratch_dir"):
        need("\n" not in env[path_key] and "\r" not in env[path_key], "Invalid environment path")
    return env
