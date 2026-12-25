from pathlib import Path
from types import SimpleNamespace

from organic_electrode.execution import Executor


def env(tmp_path, **overrides):
    value = {
        "configured": True, "target": "remote_server",
        "connection": {"method": "ssh", "host_alias": "cluster", "authentication": "ssh_config",
                       "host_key_policy": "strict", "port": 22},
        "scheduler": {"kind": "slurm", "partition": "compute", "account": "chem", "walltime": "24:00:00"},
        "gaussian": {"executable": "/opt/g16/g16", "wrapper": None},
        "work_dir": "/remote/work", "scratch_dir": "/remote/scratch",
        "resources": {"cores": 8, "memory_gb": 16},
    }
    value.update(overrides)
    return value


def test_slurm_and_pbs_scripts_use_validated_directives(tmp_path):
    executor = Executor(env(tmp_path))
    script = executor.script("/remote/run/job/attempt_001", "M-123")
    assert "#SBATCH --cpus-per-task=8" in script
    assert "#SBATCH --mem=16G" in script
    assert "#SBATCH --partition=compute" in script
    assert "#SBATCH --account=chem" in script
    assert "#SBATCH --time=24:00:00" in script
    assert "export GAUSS_SCRDIR=" in script
    assert "/opt/g16/g16 < M-123.gjf > M-123.out 2>&1" in script
    assert executor.target_dir("R-test", "M-123", 1) == "/remote/work/R-test/M-123/attempt_001"

    pbs = Executor(env(tmp_path, scheduler={"kind": "pbs", "queue": "q", "account": "a", "walltime": "10:00:00"}))
    script = pbs.script("/remote/run/job/attempt_001", "M-123")
    assert "#PBS -l nodes=1:ppn=8" in script
    assert "#PBS -l mem=16gb" in script
    assert "#PBS -q q" in script
    assert "#PBS -A a" in script
    assert "#PBS -l walltime=10:00:00" in script


def test_scheduler_directive_injection_is_rejected(tmp_path):
    executor = Executor(env(tmp_path, scheduler={"kind": "slurm", "partition": "compute\nrm -rf /"}))
    try:
        executor.script("/remote/run/job/attempt_001", "M-123")
    except ValueError as error:
        assert "Invalid scheduler" in str(error)
    else:
        raise AssertionError("unsafe scheduler value accepted")


def test_ssh_target_validation(tmp_path):
    executor = Executor(env(tmp_path))
    args = executor.ssh_args()
    assert "BatchMode=yes" in args
    assert "StrictHostKeyChecking=yes" in args
    assert args[-1] == "cluster"

    bad = Executor(env(tmp_path, connection={"method": "ssh", "host_alias": "-oProxyCommand=x"}))
    try:
        bad.ssh_args()
    except ValueError as error:
        assert "Invalid SSH host" in str(error)
    else:
        raise AssertionError("option-like SSH target accepted")


def test_closed_handles_purged_slurm_and_pbs_jobs(tmp_path):
    slurm = Executor(env(tmp_path))
    slurm.command = lambda args, cwd=None, timeout=60: SimpleNamespace(
        returncode=1, stdout="", stderr="slurm_load_jobs error: Invalid job id specified")
    assert slurm.closed("123") is True

    slurm.command = lambda args, cwd=None, timeout=60: SimpleNamespace(
        returncode=0, stdout="RUNNING\n", stderr="")
    assert slurm.closed("123") is False

    pbs = Executor(env(tmp_path, scheduler={"kind": "pbs"}))
    pbs.command = lambda args, cwd=None, timeout=60: SimpleNamespace(
        returncode=1, stdout="", stderr="qstat: Unknown Job Id 5.arrive")
    assert pbs.closed("5.arrive") is True


def test_local_launch_refuses_existing_target_directory(tmp_path):
    from pathlib import Path
    work = tmp_path / "work"
    scratch = tmp_path / "scratch"
    work.mkdir()
    scratch.mkdir()
    value = {"configured": True, "target": "local_computer",
             "connection": {"method": "local"}, "scheduler": {"kind": "none"},
             "gaussian": {"executable": "placeholder"}, "work_dir": str(work),
             "scratch_dir": str(scratch), "resources": {"cores": 1, "memory_gb": 1}}
    executor = Executor(value)
    target = executor.target_dir("R-abc", "M-1", 1)
    Path(target).mkdir(parents=True)
    local = tmp_path / "local"
    local.mkdir()
    (local / "M-1.gjf").write_text("x", encoding="utf-8")
    try:
        executor.launch(local, target, "M-1")
    except ValueError as error:
        assert "Target attempt directory already exists" in str(error)
    else:
        raise AssertionError("existing target directory was reused")


def test_ssh_get_distinguishes_transport_failure_from_missing_file(tmp_path):
    import organic_electrode.execution as execution
    executor = Executor(env(tmp_path))
    original = execution.subprocess.run
    try:
        execution.subprocess.run = lambda *a, **k: SimpleNamespace(
            returncode=255, stdout=b"", stderr=b"ssh: connect to host cluster port 22: Connection timed out")
        try:
            executor.get("/remote/a.out", tmp_path / "a.out")
        except ValueError as error:
            assert "SSH read failed" in str(error)
        else:
            raise AssertionError("transport failure was treated as a missing file")
        execution.subprocess.run = lambda *a, **k: SimpleNamespace(
            returncode=1, stdout=b"", stderr=b"cat: /remote/a.out: No such file or directory")
        assert executor.get("/remote/a.out", tmp_path / "a.out") == "missing"
    finally:
        execution.subprocess.run = original


def test_file_args_input_mode_sets_gaussian_env_and_arguments(tmp_path):
    import organic_electrode.execution as execution
    work = tmp_path / "work"
    scratch = tmp_path / "scratch"
    work.mkdir()
    scratch.mkdir()
    value = {"configured": True, "target": "local_computer",
             "connection": {"method": "local"}, "scheduler": {"kind": "none"},
             "gaussian": {"executable": "F:/G09W/g09.exe", "wrapper": None, "input_mode": "file_args"},
             "work_dir": str(work), "scratch_dir": str(scratch),
             "resources": {"cores": 1, "memory_gb": 1}}
    executor = Executor(value)
    local = tmp_path / "local"
    local.mkdir()
    (local / "M-1.gjf").write_text("x", encoding="utf-8")
    target = executor.target_dir("R-test", "M-1", 1)
    calls = []
    original = execution.subprocess.run

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        (Path(kwargs["cwd"]) / "M-1.out").write_text("ok", encoding="utf-8")
        return SimpleNamespace(returncode=0)

    try:
        execution.subprocess.run = fake_run
        result = executor.launch(local, target, "M-1")
    finally:
        execution.subprocess.run = original
    assert result["returncode"] == 0
    args, kwargs = calls[0]
    assert args == ["F:/G09W/g09.exe", "M-1.gjf", "M-1.out"]
    assert kwargs["env"]["GAUSS_SCRDIR"] == str(scratch)
    assert Path(kwargs["env"]["GAUSS_EXEDIR"]) == Path("F:/G09W")
    script = executor.script(target, "M-1")
    assert "export GAUSS_EXEDIR=" in script
    assert "F:/G09W/g09.exe M-1.gjf M-1.out" in script
