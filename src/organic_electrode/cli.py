import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from . import __version__
from .common import WorkflowError, read_json, run_lock


def parser():
    p = argparse.ArgumentParser(prog="oea", description="Organic electrode construction and Gaussian active learning")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("capabilities")
    for name in ("plan", "run"):
        cmd = sub.add_parser(name)
        cmd.add_argument("task", type=Path)
        cmd.add_argument("--output", required=True, type=Path)
        if name == "run":
            cmd.add_argument("--environment", type=Path)
            cmd.add_argument("--execute", action="store_true")
    for name in ("discover", "build", "prepare", "advance", "submit", "collect", "restart", "report", "resume", "watch", "reconcile"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--run", required=True, type=Path)
        if name in {"submit", "resume", "watch"}:
            cmd.add_argument("--environment", type=Path)
        if name in {"submit", "restart", "resume", "watch"}:
            cmd.add_argument("--execute", action="store_true")
        if name == "watch":
            cmd.add_argument("--poll-seconds", type=int, default=300)
            cmd.add_argument("--max-hours", type=float, default=72)
        if name == "reconcile":
            cmd.add_argument("--id", required=True)
            cmd.add_argument("--scheduler-id", required=True)
    doctor = sub.add_parser("doctor")
    doctor.add_argument("--environment", required=True, type=Path)
    lit = sub.add_parser("literature")
    lit.add_argument("task", type=Path)
    lit.add_argument("--output", type=Path, required=True)
    return p


def cycle(run, environment, execute):
    from . import workflow as w
    w.discover(run)
    w.build(run)
    w.prepare(run)
    if not execute:
        return {"status": "inputs_prepared", **w.report(run)}
    from .common import need
    if (run / "environment.json").exists():
        w.collect(run)
        w.restart(run)
    result = w.advance(run)
    if result["status"] != "complete":
        env_path = environment or (run / "environment.json" if (run / "environment.json").exists() else None)
        w.submit(run, env_path)
        w.collect(run)
        result = w.advance(run)
    w.report(run)
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "capabilities":
            result = {"version": __version__, "reaction": "dianhydride-diamine-imidization-v1",
                      "model": "ab-nh-ch-capped-v1", "algorithms": ["ridge", "tanimoto_krr", "random_forest", "extra_trees"],
                      "transport": ["local", "ssh", "already_on_server"], "scheduler": ["none", "pbs", "slurm"],
                      "literature": "PDF/text extraction with page evidence; agent context/figure review required",
                      "real_gaussian_validation": "requires user's configured installation"}
        elif args.command == "doctor":
            from .config import load_environment
            from .execution import Executor
            result = Executor(load_environment(args.environment)).doctor()
        elif args.command == "literature":
            from .literature import read_references
            result = read_references(args.task, read_json(args.task), args.output)
        else:
            from . import workflow as w
            from .common import need
            run = (args.output if args.command in {"plan", "run"} else args.run).resolve()
            if args.command in {"plan", "run"}:
                with run_lock(run):
                    result = w.plan(args.task, run)
                    if args.command == "run":
                        result = cycle(run, args.environment, args.execute)
            elif args.command == "watch":
                need(args.execute, "watch requires --execute")
                need(args.poll_seconds >= 5 and args.max_hours > 0, "Invalid polling or deadline")
                deadline = time.monotonic() + args.max_hours * 3600
                while True:
                    with run_lock(run):
                        result = cycle(run, args.environment, True)
                    print(json.dumps(result, ensure_ascii=False), flush=True)
                    if result["status"] == "complete" or time.monotonic() >= deadline:
                        break
                    time.sleep(args.poll_seconds)
            else:
                with run_lock(run):
                    if args.command == "resume":
                        result = cycle(run, args.environment, args.execute)
                    elif args.command in {"submit", "restart"}:
                        need(args.execute, "Use --execute to authorize computation")
                        result = w.submit(run, args.environment) if args.command == "submit" else w.restart(run)
                    elif args.command == "reconcile":
                        result = w.reconcile(run, args.id, args.scheduler_id)
                    else:
                        result = getattr(w, args.command)(run)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (WorkflowError, OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
