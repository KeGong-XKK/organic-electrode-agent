"""Local/OpenSSH transport with direct, PBS and Slurm launch adapters."""
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path, PurePosixPath

from .common import need, WorkflowError, write_text


class Executor:
    def __init__(self, env):
        self.env = env
        self.remote = env["connection"]["method"] == "ssh"
        self.scheduler = env["scheduler"]["kind"]

    def ssh_args(self):
        conn = self.env["connection"]
        target = conn.get("host_alias") or f"{conn['user']}@{conn['host']}"
        need(not target.startswith("-") and not any(c in target for c in "\n\r\x00"), "Invalid SSH host")
        args = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=15"]
        if conn.get("port"):
            args += ["-p", str(conn["port"])]
        if conn.get("jump_host_alias"):
            args += ["-J", conn["jump_host_alias"]]
        return args + [target]

    def command(self, args, cwd=None, timeout=60):
        if self.remote:
            command = shlex.join([str(v) for v in args])
            if cwd:
                command = f"cd {shlex.quote(str(cwd))} && " + command
            return subprocess.run(self.ssh_args() + [command], capture_output=True, text=True, timeout=timeout)
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)

    def put(self, local, remote):
        # Binary stdin transfer over SSH avoids scp's platform-dependent remote path parsing.
        command = f"cat > {shlex.quote(str(remote))}"
        with Path(local).open("rb") as src:
            result = subprocess.run(self.ssh_args() + [command], stdin=src, capture_output=True, timeout=60)
        need(result.returncode == 0, f"SSH upload failed: {result.stderr.decode(errors='replace')}")

    TRANSPORT_MARKERS = ("ssh:", "connection refused", "connection timed out", "host key verification failed",
                         "permission denied", "could not resolve hostname", "network is unreachable",
                         "no route to host")

    def get(self, remote, local):
        result = subprocess.run(self.ssh_args() + [f"cat -- {shlex.quote(str(remote))}"], capture_output=True, timeout=60)
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace") if isinstance(result.stderr, (bytes, bytearray)) else str(result.stderr)
            if result.returncode == 255 or any(marker in stderr.lower() for marker in self.TRANSPORT_MARKERS):
                raise WorkflowError("SSH read failed: " + stderr.strip())
            return "missing"
        path = Path(local)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".partial")
        temporary.write_bytes(result.stdout)
        os.replace(temporary, path)
        return "ok"

    def doctor(self):
        if self.remote:
            need(shutil.which("ssh"), "OpenSSH executable not found")
        executable = self.env["gaussian"].get("executable") or self.env["gaussian"].get("wrapper")
        if self.remote or self.env["connection"]["method"] == "already_on_server":
            check = self.command(["sh", "-c", 'command -v "$1" >/dev/null || test -x "$1"', "sh", executable])
            need(check.returncode == 0, "Gaussian executable/wrapper unavailable on target")
        else:
            candidate = Path(executable)
            need(shutil.which(executable) or (candidate.is_file() and os.access(candidate, os.X_OK)),
                 "Gaussian executable/wrapper not found or not executable")
        if self.scheduler != "none":
            commands = ("qsub", "qstat") if self.scheduler == "pbs" else ("sbatch", "squeue")
            for cmd in commands:
                result = self.command(["sh", "-c", 'command -v "$1"', "sh", cmd])
                need(result.returncode == 0, f"Scheduler command {cmd} unavailable")
        for directory in (self.env["work_dir"], self.env["scratch_dir"]):
            if self.remote:
                result = self.command(["sh", "-c", 'test -d "$1" && test -w "$1"', "sh", directory])
                need(result.returncode == 0, f"Remote directory missing or not writable: {directory}")
            else:
                need(Path(directory).is_dir() and os.access(directory, os.W_OK), f"Directory missing or not writable: {directory}")
        return {"status": "ready", "target": self.env["target"], "connection": self.env["connection"]["method"], "scheduler": self.scheduler}

    def target_dir(self, run_id, job_id, attempt):
        relative = f"{run_id}/{job_id}/attempt_{attempt:03}"
        if self.remote:
            return str(PurePosixPath(self.env["work_dir"]) / relative)
        return str(Path(self.env["work_dir"]).resolve() / relative)

    def gaussian_env(self):
        """Environment for Gaussian: scratch directory and executable directory when derivable."""
        g = self.env["gaussian"]
        result = dict(os.environ, GAUSS_SCRDIR=self.env["scratch_dir"])
        executable_dir = g.get("executable_dir")
        if not executable_dir:
            executable = g.get("executable") or g.get("wrapper")
            candidate = Path(executable)
            if candidate.is_absolute() or candidate.parent != Path("."):
                executable_dir = str(candidate.resolve().parent)
        if executable_dir:
            result["GAUSS_EXEDIR"] = str(executable_dir)
        return result

    def script(self, target, identifier):
        env = self.env
        resources, scheduler = env["resources"], env["scheduler"]
        lines = ["#!/bin/sh"]
        # Validate scheduler values before putting them in directives.
        for key in ("queue", "partition", "account", "walltime"):
            value = scheduler.get(key)
            need(value is None or re.fullmatch(r"[A-Za-z0-9_:.,-]+", value), f"Invalid scheduler {key}")
        if self.scheduler == "pbs":
            lines += [f"#PBS -l nodes=1:ppn={resources['cores']}", f"#PBS -l mem={resources['memory_gb']}gb"]
            for key, flag in (("queue", "-q"), ("account", "-A"), ("walltime", "-l walltime=")):
                if scheduler.get(key):
                    lines.append(f"#PBS {flag}{'' if flag.endswith('=') else ' '}{scheduler[key]}")
        elif self.scheduler == "slurm":
            lines += [f"#SBATCH --cpus-per-task={resources['cores']}", f"#SBATCH --mem={resources['memory_gb']}G"]
            for key, flag in (("partition", "partition"), ("account", "account"), ("walltime", "time")):
                if scheduler.get(key):
                    lines.append(f"#SBATCH --{flag}={scheduler[key]}")
        g = env["gaussian"]
        executable = g.get("executable") or g["wrapper"]
        lines += ["set -eu", "cd " + shlex.quote(target), "export GAUSS_SCRDIR=" + shlex.quote(env["scratch_dir"])]
        executable_dir = self.gaussian_env().get("GAUSS_EXEDIR")
        if executable_dir:
            lines.append("export GAUSS_EXEDIR=" + shlex.quote(executable_dir))
        if g.get("input_mode", "stdin") == "file_args":
            lines.append(f"{shlex.quote(executable)} {identifier}.gjf {identifier}.out")
        else:
            lines.append(f"{shlex.quote(executable)} < {identifier}.gjf > {identifier}.out 2>&1")
        return "\n".join(lines) + "\n"

    def launch(self, local_dir, target, identifier):
        local_dir = Path(local_dir)
        if self.remote:
            parent = str(PurePosixPath(target).parent)
            created = self.command(["sh", "-c", 'mkdir -p "$1" && mkdir "$2"', "sh", parent, target])
            need(created.returncode == 0, "Target attempt directory already exists or cannot be created: " + str(target))
            self.put(local_dir / f"{identifier}.gjf", str(PurePosixPath(target) / f"{identifier}.gjf"))
        else:
            try:
                Path(target).mkdir(parents=True, exist_ok=False)
            except FileExistsError as error:
                raise WorkflowError("Target attempt directory already exists: " + str(target)) from error
            shutil.copyfile(local_dir / f"{identifier}.gjf", Path(target) / f"{identifier}.gjf")
        if self.scheduler == "none" and not self.remote:
            gaussian = self.env["gaussian"]
            executable = gaussian.get("executable") or gaussian["wrapper"]
            env = self.gaussian_env()
            if gaussian.get("input_mode", "stdin") == "file_args":
                # Windows Gaussian 09W style: g09.exe input.gjf output.out
                result = subprocess.run([executable, f"{identifier}.gjf", f"{identifier}.out"],
                                        cwd=target, env=env, capture_output=True,
                                        timeout=self.env.get("timeout_seconds", 86400))
            else:
                with open(Path(target) / f"{identifier}.gjf", "rb") as inp, open(Path(target) / f"{identifier}.out", "wb") as out:
                    result = subprocess.run([executable], stdin=inp, stdout=out, stderr=subprocess.STDOUT,
                                            cwd=target, env=env, timeout=self.env.get("timeout_seconds", 86400))
            return {"state": "finished", "scheduler_id": None, "returncode": result.returncode}
        script_path = local_dir / "submit.sh"
        write_text(script_path, self.script(target, identifier))
        if self.remote:
            self.put(script_path, str(PurePosixPath(target) / "submit.sh"))
        else:
            shutil.copyfile(script_path, Path(target) / "submit.sh")
        if self.scheduler == "none":
            result = self.command(["sh", "submit.sh"], cwd=target, timeout=self.env.get("timeout_seconds", 86400))
            return {"state": "finished", "scheduler_id": None, "returncode": result.returncode}
        command = ["qsub", "submit.sh"] if self.scheduler == "pbs" else ["sbatch", "--parsable", "submit.sh"]
        result = self.command(command, cwd=target)
        response = result.stdout.strip()
        pattern = r"\d+(?:\.[A-Za-z0-9_.-]+)?" if self.scheduler == "pbs" else r"\d+(?:;[A-Za-z0-9_.-]+)?"
        need(result.returncode == 0 and re.fullmatch(pattern, response),
             f"submission_unknown: reconcile scheduler; reply={response!r}, stderr={result.stderr!r}")
        return {"state": "queued", "scheduler_id": response.split(";")[0]}

    def retrieve(self, target, local_dir, identifier):
        dest = Path(local_dir) / f"{identifier}.out"
        source = str(PurePosixPath(target) / f"{identifier}.out") if self.remote else str(Path(target) / f"{identifier}.out")
        if self.remote:
            return self.get(source, dest) == "ok"
        if Path(source).exists():
            shutil.copyfile(source, dest)
            return True
        return False

    def closed(self, scheduler_id):
        if self.scheduler == "none":
            return True
        if self.scheduler == "pbs":
            result = self.command(["qstat", "-f", scheduler_id])
            if result.returncode:
                need("unknown job id" in (result.stdout + result.stderr).lower(), "Cannot reconcile PBS job")
                return True
            return bool(re.search(r"job_state\s*=\s*[CF]", result.stdout))
        result = self.command(["squeue", "-h", "-j", scheduler_id, "-o", "%T"])
        if result.returncode:
            message = (result.stdout + result.stderr).lower()
            need("invalid job id" in message or "invalid job" in message, "Cannot reconcile Slurm job")
            # Completed jobs are purged from squeue; treat an invalid/purged ID as closed.
            return True
        return not result.stdout.strip()
