"""Check design examples and links offline; not a chemistry or execution validator."""
import json
import re
import sys
from pathlib import Path, PureWindowsPath

DEFAULT_ALGORITHMS = ("ridge", "tanimoto_krr", "random_forest", "extra_trees")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_input(value):
    require(isinstance(value, dict), "input must be an object")
    mode = value.get("mode")
    if mode == "list":
        items = value.get("items")
        require(isinstance(items, list) and bool(items), "list input must have items")
        for item in items:
            require(isinstance(item, dict) and item.get("mode") in {"name", "smiles", "class", "cid"},
                    "list items must be names, SMILES, classes or CIDs")
            validate_input(item)
    else:
        require(mode in {"name", "smiles", "class", "cid"}, "unsupported input mode")
        require(isinstance(value.get("value"), str) and bool(value["value"].strip()),
                "input value must be nonempty")


def positive_int(value):
    return type(value) is int and value > 0


def resolve_algorithms(screening):
    """Expand an omitted list; preserve explicit selections."""
    algorithms = screening.get("algorithms", list(DEFAULT_ALGORITHMS))
    require(isinstance(algorithms, list) and bool(algorithms), "algorithms must be a nonempty list")
    require(all(isinstance(item, str) and item in DEFAULT_ALGORITHMS for item in algorithms),
            "algorithm has no declared implementation in the initial design")
    require(len(set(algorithms)) == len(algorithms), "duplicate algorithms")
    return algorithms.copy()


def validate_environment(env):
    require(env.get("document_kind") == "compute_environment", "invalid environment document")
    require(env.get("schema_version") == "0.2", "expected environment schema_version 0.2")
    require(type(env["configured"]) is bool, "configured must be boolean")
    target = env["target"]
    require(target in {"local_computer", "remote_server"}, "user must select computation target")
    method = env["connection"]["method"]
    if target == "local_computer":
        require(method == "local", "local computer cannot use a remote connection")
        require(env["scheduler"]["kind"] == "none", "local example uses direct execution")
    else:
        require(method in {"ssh", "already_on_server"}, "server connection method required")
        if method == "ssh":
            conn = env["connection"]
            require(conn["authentication"] in {"ssh_config", "agent"}, "invalid authentication")
            require(conn["host_key_policy"] == "strict", "host identity must be verified")
            require(not any(key in conn for key in ("password", "private_key", "passphrase")),
                    "do not store credential contents in configuration")
            if env["configured"]:
                require(bool(conn.get("host_alias")) or bool(conn.get("host") and conn.get("user")),
                        "SSH target missing")
    require(env["scheduler"]["kind"] in {"none", "pbs", "slurm"}, "scheduler must be explicitly selected")
    require(positive_int(env["resources"]["cores"]) and positive_int(env["resources"]["memory_gb"]),
            "invalid resources")
    if env["configured"]:
        require(bool(env["gaussian"].get("executable")) or bool(env["gaussian"].get("wrapper")),
                "Gaussian executable or wrapper required")
        require(bool(env["work_dir"]) and bool(env["scratch_dir"]), "working and scratch directories required")


def validate_task(task):
    require(task.get("schema_version") == "0.2", "expected schema_version 0.2")
    require(task.get("task_kind") in {"design_request", "unresolved_draft"}, "missing task_kind")
    for side in ("a", "b"):
        component = task["components"][side]
        require(component["role"] == {"a": "dianhydride", "b": "diamine"}[side],
                "example role differs from initial template")
        validate_input(component["input"])
        require(positive_int(component["max_candidates"]), "invalid component budget")
    resolution = task["resolution"]
    require(resolution["mode"] in {"manual", "auto", "literature", "hybrid"}, "invalid resolution mode")
    require(type(resolution["allow_template_defaults"]) is bool, "default policy must be boolean")
    require(isinstance(resolution["explicit_overrides"], dict), "overrides must be an object")
    require(resolution["on_ambiguity"] == "record_alternatives_and_ask", "missing ambiguity policy")
    references = task["references"]
    require(isinstance(references, list), "references must be a list")
    seen = set()
    for ref in references:
        require(ref["id"] not in seen, "duplicate reference ID")
        seen.add(ref["id"])
        require(ref["role"] in {"main_text", "supporting_information"}, "invalid reference role")
        if ref["kind"] == "file":
            path = ref["path"]
            require(isinstance(path, str) and bool(path.strip()), "empty reference path")
            require(not Path(path).is_absolute() and not PureWindowsPath(path).drive
                    and not PureWindowsPath(path).root, "example reference paths must be relative")
        else:
            require(ref["kind"] in {"doi", "url"} and bool(ref.get("value")), "invalid reference")
    for ref in references:
        if ref.get("parent_id") is not None:
            require(ref["parent_id"] in seen and ref["parent_id"] != ref["id"], "invalid reference parent")
    if resolution["mode"] == "literature":
        require(bool(references), "literature mode requires references")
    budget = task["budget"]
    for key in ("max_candidates", "max_job_submissions", "max_concurrent_jobs"):
        require(positive_int(budget[key]), "invalid budget: " + key)
    require(type(budget["max_retries_per_molecule"]) is int
            and budget["max_retries_per_molecule"] >= 0, "invalid retry limit")
    require(budget["max_concurrent_jobs"] <= budget["max_job_submissions"], "concurrency exceeds budget")
    screening = task["screening"]
    require(screening["mode"] == "active_learning", "default workflow must be active learning")
    resolve_algorithms(screening)
    for key in ("initial_samples", "batch_size", "max_rounds"):
        require(positive_int(screening[key]), "invalid active learning size: " + key)
    require(screening["initial_samples"] <= budget["max_job_submissions"], "initial set exceeds job budget")
    require(screening["initial_samples"] <= budget["max_candidates"], "initial set exceeds candidate budget")
    require(screening["objective"] == "minimize_gap", "unsupported objective")
    require(screening["acquisition"] == "lowest_predicted_gap", "unsupported acquisition")
    require(screening["branch_policy"] == "independent_shared_dft", "branch labels must remain independent")
    require(task["execution"]["mode"] == "prepare_only", "design examples must not submit jobs")
    environment = task["execution"].get("environment")
    require(environment is None or isinstance(environment, str) and bool(environment.strip()),
            "environment must be unresolved or a configuration path")
    if task["task_kind"] == "design_request":
        automatic = resolution["mode"] in {"auto", "hybrid"}
        defaults = resolution["allow_template_defaults"]
        require(automatic or task["reaction_template"] is not None,
                "unresolved reaction_template requires auto/hybrid mode or unresolved_draft")
        require(automatic or defaults or (task["model"] is not None and task["quantum"] is not None),
                "unresolved model/quantum requires auto/hybrid mode, template defaults or unresolved_draft")
    for field, value in resolution["explicit_overrides"].items():
        parts = field.split(".")
        require(parts[0] in {"model", "quantum", "reaction_template"},
                "override targets unsupported field: " + field)
        current = task
        present = True
        for key in parts:
            if not isinstance(current, dict) or key not in current or current[key] is None:
                present = False
                break
            current = current[key]
        if present:
            require(current == value, "explicit override conflicts with example: " + field)


def main():
    root = Path(__file__).resolve().parents[1]
    paths = [Path(arg) for arg in sys.argv[1:]] or sorted([
        *(root / "examples").rglob("*.json"), *(root / "configs" / "environments").glob("*.json")])
    errors = []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if data.get("document_kind") == "compute_environment":
                validate_environment(data)
            else:
                validate_task(data)
            print("PASS", path.name)
        except (ValueError, KeyError, TypeError, OSError) as error:
            errors.append(f"{path}: {error}")
    if len(sys.argv) == 1:
        for path in root.rglob("*.md"):
            text = path.read_text(encoding="utf-8")
            # Inline/fenced code may contain SMARTS such as [N](=O); ignore it for link checks.
            text = re.sub(r"```.*?```", "", text, flags=re.S)
            text = re.sub(r"`[^`]*`", "", text)
            for link in re.findall(r"\]\(([^)]+)\)", text):
                if "://" not in link and not (path.parent / link.split("#")[0]).exists():
                    errors.append(f"{path}: missing link {link}")
    for error in errors:
        print("FAIL", error, file=sys.stderr)
    print(f"Checked {len(paths)} example(s); {len(errors)} error(s). Chemistry and engines not tested.")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
