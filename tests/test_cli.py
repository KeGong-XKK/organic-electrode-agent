import json
from pathlib import Path

from organic_electrode import cli
from organic_electrode.common import read_json


def test_capabilities_lists_implemented_backends(capsys):
    assert cli.main(["capabilities"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["algorithms"] == ["ridge", "tanimoto_krr", "random_forest", "extra_trees"]
    assert result["transport"] == ["local", "ssh", "already_on_server"]
    assert result["scheduler"] == ["none", "pbs", "slurm"]


def test_cli_plan_minimal_auto_example(tmp_path, capsys):
    root = Path(__file__).resolve().parents[1]
    run = tmp_path / "run with spaces"
    assert cli.main(["plan", str(root / "examples/minimal-auto.json"), "--output", str(run)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "planned"
    assert output["algorithms"] == ["ridge", "tanimoto_krr", "random_forest", "extra_trees"]
    resolved = read_json(run / "resolved-task.json")
    assert resolved["reaction_template"] == "dianhydride-diamine-imidization-v1"
    assert resolved["model"]["template"] == "ab-nh-ch-capped-v1"
    report = read_json(run / "resolution-report.json")
    assert report["field_defaults"]["reaction_template"].startswith("auto_inferred")
    assert report["field_defaults"]["model.template"].startswith("auto_inferred")
    assert report["field_defaults"]["quantum.method"] == "template_default"
