import json

import pytest

from organic_electrode.common import read_json, save_json, WorkflowError
from organic_electrode.literature import read_references


def test_literature_extracts_page_evidence_and_never_auto_resolves(tmp_path):
    ref = tmp_path / "paper.txt"
    ref.write_text(
        "Computational methods (Figure 2): geometries were optimized at the B3LYP/Def2SVP level "
        "with GD3BJ dispersion and SMD solvation in water using Gaussian 16. "
        "Frequency calculations confirmed no imaginary frequencies; charge 0, multiplicity 1. "
        "We used an N-H capped finite molecular model.",
        encoding="utf-8",
    )
    task_path = tmp_path / "task.json"
    task = {"references": [
        {"id": "paper-1", "kind": "file", "path": "paper.txt", "role": "main_text"},
        {"id": "paper-doi", "kind": "doi", "value": "10.1000/example", "role": "main_text"},
    ]}
    save_json(task_path, task)
    output = tmp_path / "literature"
    report = read_references(task_path, task, output)

    assert report["automatic_protocol_resolution"] is False
    assert report["sources"][0]["status"] == "text_extracted"
    assert any(source["status"] == "full_text_required" for source in report["sources"])
    assert list(output.glob("*-page-0001.txt"))
    values = report["candidate_values"]
    assert any(value.lower() == "b3lyp" for value in values["quantum.method"])
    assert any(value.lower() == "def2svp" for value in values["quantum.basis"])
    assert any("gd3bj" in value.lower() for value in values["quantum.dispersion"])
    assert any(value.lower() == "smd" for value in values["quantum.solvation.model"])
    assert any(value.lower() == "water" for value in values["quantum.solvation.solvent"])
    assert any(value.lower().startswith("gaussian 16") for value in values["software.version"])
    matched = [item for item in report["evidence"] if item["value"] is not None]
    assert matched and all(item["pdf_page"] == 1 and item["status"] == "requires_context_review" for item in matched)
    assert any(item["locator"]["figure"] == "Figure 2" for item in matched)
    assert matched[0]["evidence_excerpt"]
    assert read_json(output / "method-evidence.json")["sources"][0]["id"] == "paper-1"


def test_literature_reports_conflicts_and_missing_files(tmp_path):
    (tmp_path / "a.txt").write_text("Optimized with B3LYP.", encoding="utf-8")
    (tmp_path / "b.txt").write_text("Optimized with PBE0.", encoding="utf-8")
    task_path = tmp_path / "task.json"
    task = {"references": [
        {"id": "a", "kind": "file", "path": "a.txt", "role": "main_text"},
        {"id": "b", "kind": "file", "path": "b.txt", "role": "main_text"},
    ]}
    save_json(task_path, task)
    report = read_references(task_path, task, tmp_path / "out")
    assert "quantum.method" in report["potential_conflicts"]

    missing = {"references": [{"id": "x", "kind": "file", "path": "missing.pdf", "role": "main_text"}]}
    with pytest.raises(WorkflowError, match="Reference missing"):
        read_references(task_path, missing, tmp_path / "out2")


def test_literature_extracts_parenthesized_basis_and_dispersion(tmp_path):
    (tmp_path / "paper.txt").write_text(
        "Geometry optimization used B3LYP/6-31G(d,p) with D3(BJ) in water.", encoding="utf-8")
    task_path = tmp_path / "task.json"
    task = {"references": [{"id": "p", "kind": "file", "path": "paper.txt", "role": "main_text"}]}
    save_json(task_path, task)
    report = read_references(task_path, task, tmp_path / "out")
    assert any(value.lower() == "6-31g(d,p)" for value in report["candidate_values"]["quantum.basis"])
    assert not any(value.lower() == "6-31g" for value in report["candidate_values"]["quantum.basis"])
    assert any("d3(bj)" in value.lower() for value in report["candidate_values"]["quantum.dispersion"])
    missing = [item for item in report["evidence"] if item["value"] is None]
    assert missing and all(item["status"] == "not_detected_in_extracted_text" and item["absence_verified"] is False for item in missing)
    assert report["not_detected_is_not_proof_of_absence"] is True
