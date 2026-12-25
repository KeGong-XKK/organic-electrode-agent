import copy
import json

import pytest
from rdkit import Chem

from organic_electrode import templates as T
from organic_electrode.chemistry import construct as legacy_construct


def builtin(template_id):
    return T.registry()[template_id]["definition"]


def test_builtin_templates_and_validation_examples():
    entries = T.registry()
    assert set(entries) == {
        "dianhydride-diamine-imidization-v1", "diacid-diamine-amide-v1",
        "dialdehyde-diamine-imine-v1", "diisocyanate-diol-urethane-v1", "diacid-diol-ester-v1",
    }
    for identifier, entry in entries.items():
        template = entry["definition"]
        assert entry["source"].startswith("builtin:")
        assert len(entry["digest"]) == 64
        assert template["template_id"] == identifier
        for example in template["validation_examples"]:
            rows, truncated = T.construct(example["a"], example["b"], template)
            assert rows and not truncated
            assert all(row["formula"] == example["expected_formula"] for row in rows)
            assert all(row["template_id"] == identifier for row in rows)


def test_new_templates_preserve_terminal_groups():
    cases = [
        ("diacid-diamine-amide-v1", "O=C(O)CCC(=O)O", "NCCN", ["C(=O)O", "[NH2]"]),
        ("dialdehyde-diamine-imine-v1", "O=Cc1ccc(C=O)cc1", "NCCN", ["[CH]=O", "[NH2]", "C=N"]),
        ("diisocyanate-diol-urethane-v1", "O=C=NCCCCCCN=C=O", "OCCO", ["N=C=O", "[OH]", "C(=O)O"]),
        ("diacid-diol-ester-v1", "O=C(O)CCC(=O)O", "OCCO", ["C(=O)O", "[OH]", "C(=O)O"]),
    ]
    for identifier, a, b, patterns in cases:
        products, _ = T.construct(a, b, builtin(identifier))
        assert products
        mol = Chem.MolFromSmiles(products[0]["product_smiles"])
        for pattern in patterns:
            assert mol.HasSubstructMatch(Chem.MolFromSmarts(pattern)), (identifier, pattern, products[0]["product_smiles"])


def test_schema_rejects_unknown_fields_and_bad_operations():
    base = builtin("diacid-diamine-amide-v1")

    bad = copy.deepcopy(base)
    bad["unexpected"] = 1
    with pytest.raises(T.TemplateError, match="Unknown template fields"):
        T.validate_template_dict(bad)

    bad = copy.deepcopy(base)
    bad["coupling"]["operations"].append({"op": "run_python", "target": "a.c"})
    with pytest.raises(T.TemplateError, match="unsupported op"):
        T.validate_template_dict(bad)

    bad = copy.deepcopy(base)
    bad["roles"]["a"]["site_atoms"]["c"] = 99
    with pytest.raises(T.TemplateError, match="outside SMARTS atom count"):
        T.validate_template_dict(bad)

    bad = copy.deepcopy(base)
    bad["capping"]["a"] = [{"op": "add_atom", "id": "x", "element": "N", "hydrogens": 1, "bonds": []},
                           {"op": "add_atom", "id": "x", "element": "C", "hydrogens": 0, "bonds": []}]
    with pytest.raises(T.TemplateError, match="duplicate added atom id"):
        T.validate_template_dict(bad)

    bad = copy.deepcopy(base)
    bad["coupling"]["operations"][0]["between"] = ["b.unknown", "a.c"]
    with pytest.raises(T.TemplateError, match="unknown site atom"):
        T.validate_template_dict(bad)


def test_site_count_and_formula_balance_errors():
    base = builtin("diacid-diamine-amide-v1")
    bad = copy.deepcopy(base)
    bad["roles"]["a"]["required_sites"] = 3
    with pytest.raises(T.TemplateError, match="expected 3 applicable sites"):
        T.construct("O=C(O)CCC(=O)O", "NCCN", T.validate_template_dict(bad))

    bad = copy.deepcopy(base)
    bad["formula_delta"] = {"H": -1, "O": -1}
    with pytest.raises(T.TemplateError, match="element_balance_failed"):
        T.construct("O=C(O)CCC(=O)O", "NCCN", T.validate_template_dict(bad))

    bad = copy.deepcopy(base)
    bad["capping"]["a"] = [{"op": "bond", "between": ["a.c", "b.c"], "order": 1}]
    with pytest.raises(T.TemplateError, match="capping selector"):
        T.validate_template_dict(bad)


def test_infer_template_by_roles_and_ambiguity():
    entries = T.registry()
    components = {"a": {"role": "dianhydride", "input": {"mode": "smiles", "value": "O=C1OC(=O)c2cc3C(=O)OC(=O)c3cc12"}},
                  "b": {"role": "diamine", "input": {"mode": "smiles", "value": "NCCN"}}}
    assert T.infer_template(components, entries)["template_id"] == "dianhydride-diamine-imidization-v1"
    components["a"]["role"] = "diacid"
    components["a"]["input"]["value"] = "O=C(O)CCC(=O)O"
    assert T.infer_template(components, entries)["template_id"] == "diacid-diamine-amide-v1"
    components["a"]["role"] = "unknown_role"
    with pytest.raises(T.TemplateError, match="No template matches"):
        T.infer_template(components, entries)
    duplicated = dict(entries)
    duplicate = copy.deepcopy(entries["diacid-diamine-amide-v1"])
    duplicate["definition"]["template_id"] = "diacid-diamine-amide-v2"
    duplicated["diacid-diamine-amide-v2"] = duplicate
    components["a"]["role"] = "diacid"
    with pytest.raises(T.TemplateError, match="Ambiguous"):
        T.infer_template(components, duplicated)


def test_validate_template_file_reports_examples(tmp_path):
    valid = tmp_path / "valid.json"
    valid.write_text(json.dumps(builtin("diacid-diamine-amide-v1")), encoding="utf-8")
    report = T.validate_template_file(valid)
    assert report["valid"] is True and report["examples"] and all(item["passed"] for item in report["examples"])

    bad_data = builtin("diacid-diamine-amide-v1")
    bad_data["validation_examples"][0]["expected_formula"] = "C1H1"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(bad_data), encoding="utf-8")
    report = T.validate_template_file(bad)
    assert report["valid"] is False and report["errors"]


def test_legacy_construct_reexports_default_template():
    rows, truncated = legacy_construct("O=C1OC(=O)c2cc3C(=O)OC(=O)c3cc12", "NCCN")
    assert rows and not truncated and rows[0]["model"] == "ab-nh-ch-capped-v1"
