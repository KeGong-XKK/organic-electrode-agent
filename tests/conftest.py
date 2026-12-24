import copy
import json
from pathlib import Path

import pytest

PMDA = "O=C1OC(=O)c2cc3C(=O)OC(=O)c3cc12"
NTCDA = "O1C(=O)c2ccc3c4c(ccc(c24)C1=O)C(=O)OC3=O"
BTDA = "O=C(c1ccc2c(c1)C(=O)OC2=O)c1ccc2c(c1)C(=O)OC2=O"


@pytest.fixture
def task():
    root = Path(__file__).resolve().parents[1]
    value = json.loads((root / "examples/ntcda-diamines.json").read_text(encoding="utf-8"))
    value["components"]["a"].update(input={"mode": "smiles", "value": NTCDA}, max_candidates=1)
    bs = ["N" + "C" * n + "N" for n in range(2, 10)] + [
        "Nc1ccc(N)cc1", "Nc1ncc(N)cc1", "Cc1cc(N)ccc1N", "Nc1ccc2cc(N)ccc2c1"]
    value["components"]["b"].update(input={"mode": "list", "items": [{"mode": "smiles", "value": s} for s in bs]}, max_candidates=20)
    value["model"]["num_conformers"] = 1
    value["screening"].update(initial_samples=10, batch_size=1, max_rounds=2)
    value["budget"].update(max_candidates=20, max_job_submissions=40, max_concurrent_jobs=2)
    value["execution"] = {"mode": "execute", "environment": None}
    return value


@pytest.fixture
def fast_trees(monkeypatch):
    from organic_electrode import learning
    for name in ("random_forest", "extra_trees"):
        p = dict(learning.PARAMETERS[name], n_estimators=8)
        monkeypatch.setitem(learning.PARAMETERS, name, p)
