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
