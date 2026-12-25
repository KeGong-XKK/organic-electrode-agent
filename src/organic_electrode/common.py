import csv
import hashlib
import json
import math
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class WorkflowError(ValueError):
    pass


def need(condition, message):
    if not condition:
        raise WorkflowError(message)


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    return hashlib.sha256(value).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _platform_path(path):
    """Return a Windows extended-length path when needed to avoid MAX_PATH failures."""
    path = Path(path)
    if os.name != "nt":
        return path
    absolute = os.path.abspath(str(path))
    if absolute.startswith("\\\\?\\"):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute.lstrip("\\"))
    if len(absolute) >= 240:
        return Path("\\\\?\\" + absolute)
    return path


def write_text(path, text):
    target = _platform_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=target.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def save_json(path, value):
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def save_csv(path, rows, fields):
    import io
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    write_text(path, buf.getvalue())


@contextmanager
def run_lock(run):
    """Portable exclusive coordinator lock. Never silently steal a stale lock."""
    path = Path(run) / ".coordinator.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise WorkflowError(f"Run is locked: {path}. Verify the old process stopped before removing this lock.")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"pid": os.getpid(), "created": now()}, f)
        yield
    finally:
        path.unlink(missing_ok=True)


def adaptive_initial_size(candidate_count, max_submissions):
    """Default active-learning initial set from the actual candidate count.

    Rule: 10 candidates -> all 10; otherwise max(10, ceil(0.4 * N)) but leave at
    least one candidate for selection, capped by the total submission budget.
    """
    if type(candidate_count) is not int or candidate_count < 10:
        raise WorkflowError(f"Active learning requires at least 10 candidate molecules; found {candidate_count}")
    if type(max_submissions) is not int or max_submissions < 10:
        raise WorkflowError("Active learning requires max_job_submissions >= 10")
    if candidate_count == 10:
        initial = 10
    else:
        initial = min(max(10, math.ceil(0.4 * candidate_count)), candidate_count - 1)
    initial = min(initial, max_submissions)
    if initial < 10:
        raise WorkflowError("Active learning requires at least 10 initial labels within the submission budget")
    return initial


def adaptive_batch_size(candidate_count):
    """Default per-round batch size: 10% of candidates, clamped to 1..10."""
    if type(candidate_count) is not int or candidate_count < 1:
        raise WorkflowError("candidate_count must be a positive integer")
    return max(1, min(10, math.ceil(0.1 * candidate_count)))
