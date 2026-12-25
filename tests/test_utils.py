import os

from organic_electrode import workflow as w
from organic_electrode.common import _platform_path, write_text


def test_atomic_write_supports_long_paths(tmp_path):
    deep = tmp_path
    while len(str(deep / "file.txt")) < 300:
        deep = deep / ("long_directory_" + "x" * 40)
    target = deep / "file.txt"
    write_text(target, "ok")
    assert _platform_path(target).read_text(encoding="utf-8") == "ok"


def test_state_sqlite_connection_is_closed(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    w.state_save(run, {"baseline": [], "labels": {}, "branches": {}, "attempts": [], "stage": "planned"})
    assert w.state_load(run)["stage"] == "planned"
    os.replace(run / "state.sqlite", run / "moved.sqlite")
    assert (run / "moved.sqlite").exists()
