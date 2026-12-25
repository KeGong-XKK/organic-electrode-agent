import json

import pytest

from organic_electrode.chemistry import scaffold
from organic_electrode.common import WorkflowError
from organic_electrode.discovery import PubChem, discover_component, select_diverse


class StubPubChem:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def resolve(self, entry, cap):
        self.calls.append((entry, cap))
        return self.responses[entry["value"]]


def diamine_component(value="aromatic_primary_diamine", max_candidates=2):
    return {"role": "diamine", "input": {"mode": "class", "value": value}, "max_candidates": max_candidates}


def test_discover_component_filters_validates_deduplicates_and_keeps_provenance():
    pda = "Nc1ccc(N)cc1"
    pda_alt = "Nc1ccc(N)cc1"
    non_aromatic = "NCCN"
    invalid = "NCC"
    records = [
        {"smiles": pda, "source": {"provider": "pubchem", "source_id": 1}},
        {"smiles": non_aromatic, "source": {"provider": "pubchem", "source_id": 2}},
        {"smiles": pda_alt, "source": {"provider": "pubchem", "source_id": 3}},
        {"smiles": invalid, "source": {"provider": "pubchem", "source_id": 4}},
    ]
    client = StubPubChem({"aromatic_primary_diamine": (records, False)})
    accepted, rejected, truncated = discover_component(diamine_component(), client)
    assert [row["smiles"] for row in accepted] == ["Nc1ccc(N)cc1"]
    assert len(accepted[0]["provenance"]) == 2
    assert {row["source_id"] for row in accepted[0]["provenance"]} == {1, 3}
    assert len(rejected) == 2
    assert truncated is False


def test_discover_component_marks_cap_truncation_and_user_smiles():
    pda = {"smiles": "Nc1ccc(N)cc1", "source": {"source_kind": "user_supplied"}}
    ppd = {"smiles": "Nc1cccc(N)c1", "source": {"source_kind": "user_supplied"}}
    client = StubPubChem({"aromatic_primary_diamine": ([pda, ppd], True)})
    accepted, rejected, truncated = discover_component(diamine_component(max_candidates=1), client)
    assert len(accepted) == 1 and truncated is True
    assert not rejected

    user = {"role": "diamine", "input": {"mode": "smiles", "value": "NCCN"}, "max_candidates": 1}
    accepted, rejected, truncated = discover_component(user, StubPubChem({}))
    assert [row["smiles"] for row in accepted] == ["NCCN"]
    assert not truncated


def test_pubchem_class_query_uses_smarts_endpoint_and_property_smiles(tmp_path):
    class Stub(PubChem):
        def __init__(self):
            self.directory = tmp_path
            self.calls = []
            self.index = {"requests": 0, "queries": {}}

        def request(self, endpoint, data=None):
            self.calls.append((endpoint, data))
            if endpoint.endswith("/cids/JSON"):
                return {"IdentifierList": {"CID": [123]}}, "q1"
            return {"PropertyTable": {"Properties": [
                {"CID": 123, "SMILES": "Nc1ccc(N)cc1", "ConnectivitySMILES": "Nc1ccc(N)cc1"}]}}, "q2"

    client = Stub()
    entries, truncated = client.resolve({"mode": "class", "value": "aromatic_primary_diamine"}, 10)
    assert not truncated
    assert entries[0]["smiles"] == "Nc1ccc(N)cc1"
    assert entries[0]["source"]["source_id"] == 123
    cid_endpoint, cid_data = client.calls[0]
    assert cid_endpoint == "/compound/fastsubstructure/smarts/cids/JSON"
    assert "smarts" in cid_data and "[NX3;H2]-c" in cid_data["smarts"]
    assert cid_data["MaxRecords"] == 10


def test_pubchem_rejects_unknown_class_query(tmp_path):
    client = PubChem(tmp_path / "sources", {"max_requests": 1, "max_retries": 0, "use_cache": False},
                     opener=lambda *a, **k: (_ for _ in ()).throw(AssertionError("network must not be called")))
    with pytest.raises(WorkflowError, match="Unsupported class query"):
        client.resolve({"mode": "class", "value": "unknown_class"}, 10)


def source(sid):
    return {"provider": "pubchem", "source_id": sid, "source_kind": "database_record"}


def test_select_diverse_prefers_scaffold_coverage_over_input_order():
    smiles = [
        "Nc1ccc(N)cc1", "Nc1cccc(N)c1", "Nc1ccccc1N", "Cc1cc(N)ccc1N",
        "NCCN", "Nc1ncc(N)cc1", "Nc1ccc2cc(N)ccc2c1", "Nc1ccc(-c2ccc(N)cc2)cc1",
        "Nc1ccc(Oc2ccc(N)cc2)cc1",
    ]
    records = [{"smiles": value, "source": source(index)} for index, value in enumerate(smiles)]
    selected = select_diverse(records, 4)
    assert len(selected) == 4
    assert len({scaffold(row["smiles"]) for row in selected}) == 4
    assert [row["smiles"] for row in selected] != smiles[:4]


def test_discover_component_uses_diverse_selection_for_database_results():
    values = [
        "Nc1ccc(N)cc1", "Nc1cccc(N)c1", "Nc1ccccc1N",
        "Nc1ncc(N)cc1", "Nc1ccc2cc(N)ccc2c1", "Nc1ccc(-c2ccc(N)cc2)cc1",
    ]
    records = [{"smiles": value, "source": source(index)} for index, value in enumerate(values)]
    client = StubPubChem({"aromatic_primary_diamine": (records, False)})
    accepted, rejected, truncated = discover_component(diamine_component(max_candidates=3), client)
    assert len(accepted) == 3 and truncated is True
    assert len({scaffold(row["smiles"]) for row in accepted}) == 3
    assert [row["smiles"] for row in accepted] != values[:3]


def test_discover_component_preserves_user_smiles_order_when_over_cap():
    values = ["NCCN", "Nc1ccc(N)cc1", "Nc1ncc(N)cc1"]
    component = {
        "role": "diamine",
        "input": {"mode": "list", "items": [{"mode": "smiles", "value": value} for value in values]},
        "max_candidates": 2,
    }
    accepted, rejected, truncated = discover_component(component, StubPubChem({}))
    assert [row["smiles"] for row in accepted] == values[:2]
    assert truncated is True


SUBSTITUENTS = ["C", "CC", "CCC", "CCCC", "CC(C)C", "C(C)(C)C", "F", "Cl", "Br", "I", "OC", "OCC",
                "OCCC", "OC(C)C", "OCC(F)(F)F", "C#N", "C(=O)C", "C(=O)O", "C(=O)OC", "C(=O)N",
                "C(=O)NC", "C(F)(F)F", "C(F)F", "C(Cl)Cl", "C(Br)(Br)Br", "N1CCOCC1", "C1CC1",
                "C1CCC1", "C1CCCC1", "C1CCCCC1", "C=C", "CC=C", "C#C", "CC#C", "S(=O)(=O)C", "SC", "OCO"]


def test_select_diverse_handles_large_input_without_dense_matrix():
    import time
    from rdkit import Chem
    records = []
    for first in SUBSTITUENTS:
        for second in SUBSTITUENTS:
            if first == second:
                continue
            smiles = f"Nc1c({first})c(N)c({second})cc1"
            if Chem.MolFromSmiles(smiles) is not None:
                records.append({"smiles": smiles, "source": source(len(records))})
    assert len(records) > 1200
    start = time.time()
    selected = select_diverse(records, 20)
    elapsed = time.time() - start
    assert len(selected) == 20
    assert len({row["smiles"] for row in selected}) == 20
    assert elapsed < 20


def test_discover_component_populates_funnel_stats():
    pda = "Nc1ccc(N)cc1"
    records = [
        {"smiles": pda, "source": {"provider": "pubchem", "source_id": 1}},
        {"smiles": "NCCN", "source": {"provider": "pubchem", "source_id": 2}},
        {"smiles": pda, "source": {"provider": "pubchem", "source_id": 3}},
        {"smiles": "NCC", "source": {"provider": "pubchem", "source_id": 4}},
    ]
    stats = {}
    accepted, rejected, truncated = discover_component(
        diamine_component(), StubPubChem({"aromatic_primary_diamine": (records, False)}), stats=stats)
    assert stats["input_entries"] == 1
    assert stats["raw_records"] == 4
    assert stats["rejected"] == 2
    assert stats["unique_valid"] == 1
    assert stats["cap"] == 2
    assert stats["selected"] == 1
    assert stats["selection"] == "input_order_within_cap"
    assert stats["request_limit"] == 100
