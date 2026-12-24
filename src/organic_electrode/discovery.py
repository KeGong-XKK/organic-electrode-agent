"""Bounded PubChem PUG REST queries with raw response provenance."""
import json
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import numpy as np
from rdkit import Chem, DataStructs
from rdkit.Chem import rdFingerprintGenerator
from rdkit.Chem.Scaffolds import MurckoScaffold

from .chemistry import validate_monomer
from .common import digest, now, read_json, save_json, need, WorkflowError

DIVERSITY_FP = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048, includeChirality=True)


def scaffold_key(smiles):
    mol = Chem.MolFromSmiles(smiles)
    need(mol is not None, "invalid_smiles")
    scaffold = MurckoScaffold.MurckoScaffoldSmiles(mol=mol)
    return "ring:" + scaffold if scaffold else "acyclic"


def select_diverse(records, limit, smiles_key="smiles"):
    """Pick up to ``limit`` records: one per ring scaffold first, then max-min Tanimoto.
    Deterministic for a given input order; falls back to the input order when no selection is needed.
    """
    records = list(records)
    if len(records) <= limit:
        return records
    fingerprints = []
    groups = {}
    for record in records:
        mol = Chem.MolFromSmiles(record[smiles_key])
        if mol is None:
            continue
        index = len(fingerprints)
        fingerprints.append(DIVERSITY_FP.GetFingerprint(mol))
        groups.setdefault(scaffold_key(record[smiles_key]), []).append(index)
    count = len(fingerprints)
    if count <= limit:
        return [record for record in records if Chem.MolFromSmiles(record[smiles_key]) is not None]
    similarity = np.zeros((count, count), dtype=np.float32)
    for index in range(count):
        similarity[index] = DataStructs.BulkTanimotoSimilarity(fingerprints[index], fingerprints)
    representatives = []
    for members in groups.values():
        if len(members) == 1:
            representatives.append(members[0])
        else:
            block = similarity[np.ix_(members, members)]
            representatives.append(members[int(np.argmax(block.sum(axis=1)))])
    selected = []
    chosen = np.zeros(count, dtype=bool)

    def add(index):
        selected.append(index)
        chosen[index] = True

    def fill(candidates):
        if not selected:
            candidate_array = np.asarray(candidates, dtype=int)
            block = similarity[np.ix_(candidate_array, candidate_array)]
            add(int(candidate_array[int(np.argmax(block.sum(axis=1)))]))
        while len(selected) < limit:
            available = [index for index in candidates if not chosen[index]]
            if not available:
                break
            max_similarity = similarity[np.ix_(available, selected)].max(axis=1)
            add(available[int(np.argmin(max_similarity))])

    if len(representatives) >= limit:
        fill(sorted(representatives))
    else:
        for index in sorted(representatives):
            add(index)
        fill([index for index in range(count) if not chosen[index]])
    return [records[index] for index in selected]

BASE = "https://pubchem.ncbi.nlm.nih.gov/rest/pug"
# Disconnected SMARTS components are treated by PubChem as an AND of two distinct matches.
# Local validate_monomer filters the returned records strictly afterwards.
CLASS_QUERIES = {
    "aromatic_primary_diamine": {"kind": "smarts", "query": "[NX3;H2]-c.[NX3;H2]-c"},
    "primary_diamine": {"kind": "smarts", "query": "[NX3;H2]-[#6].[NX3;H2]-[#6]"},
    "cyclic_dianhydride": {
        "kind": "smarts",
        "query": "[#6;R](=[#8])-[#8;R]-[#6;R](=[#8]).[#6;R](=[#8])-[#8;R]-[#6;R](=[#8])",
    },
}


class PubChem:
    def __init__(self, directory, settings, opener=urlopen, sleeper=time.sleep):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.settings, self.opener, self.sleep = settings, opener, sleeper
        self.index_path = self.directory / "index.json"
        self.index = read_json(self.index_path) if self.index_path.exists() else {"requests": 0, "queries": {}}

    def request(self, endpoint, data=None):
        key = digest({"endpoint": endpoint, "data": data})
        path = self.directory / (key + ".json")
        if self.settings.get("use_cache", True) and path.exists():
            return read_json(path), key
        for attempt in range(self.settings.get("max_retries", 3) + 1):
            need(self.index["requests"] < self.settings["max_requests"], "PubChem request budget exhausted")
            self.index["requests"] += 1
            save_json(self.index_path, self.index)
            self.sleep(0.25)
            request = Request(BASE + endpoint, data=urlencode(data).encode() if data else None,
                              headers={"User-Agent": "organic-electrode-agent/0.1", "Accept": "application/json"})
            try:
                with self.opener(request, timeout=40) as response:
                    raw = response.read()
                value = json.loads(raw)
                save_json(path, value)
                self.index["queries"][key] = {"url": BASE + endpoint, "parameters": data, "retrieved_at": now(),
                                             "raw_response": path.name, "sha256": digest(raw)}
                save_json(self.index_path, self.index)
                return value, key
            except HTTPError as error:
                if error.code == 404:
                    # Explicit no-records response; persist it separately from network failures.
                    value = {"IdentifierList": {"CID": []}, "status": "not_found"}
                    save_json(path, value)
                    self.index["queries"][key] = {"url": BASE + endpoint, "parameters": data,
                                                 "retrieved_at": now(), "http_status": 404}
                    save_json(self.index_path, self.index)
                    return value, key
                if error.code not in {429, 500, 502, 503, 504} or attempt == self.settings.get("max_retries", 3):
                    raise WorkflowError(f"PubChem HTTP {error.code}: {endpoint}") from error
            except (URLError, TimeoutError) as error:
                if attempt == self.settings.get("max_retries", 3):
                    raise WorkflowError(f"PubChem network_failed: {error}") from error
            self.sleep(min(2**attempt, 8))

    def resolve(self, entry, cap):
        mode, value = entry["mode"], str(entry["value"])
        if mode == "name":
            result, query = self.request(f"/compound/name/{quote(value, safe='')}/cids/JSON")
        elif mode == "cid":
            need(value.isdigit(), "CID must contain digits")
            result, query = {"IdentifierList": {"CID": [int(value)]}}, None
        else:
            need(mode == "class", "Unsupported input mode")
            spec = CLASS_QUERIES.get(value)
            need(spec is not None, "Unsupported class query; provide explicit names/SMILES")
            result, query = self.request(f"/compound/fastsubstructure/{spec['kind']}/cids/JSON",
                                         {spec["kind"]: spec["query"], "MaxRecords": cap})
        need("IdentifierList" in result, "Unexpected PubChem search response; query may require asynchronous handling")
        cids = result["IdentifierList"]["CID"]
        truncated = len(cids) >= cap
        entries = []
        for start in range(0, min(len(cids), cap), 50):
            batch = cids[start:min(start + 50, cap)]
            props, prop_query = self.request(f"/compound/cid/{','.join(map(str, batch))}/property/CanonicalSMILES,IsomericSMILES/JSON")
            need("PropertyTable" in props, "Unexpected PubChem property response")
            for record in props["PropertyTable"]["Properties"]:
                smiles = record.get("SMILES") or record.get("IsomericSMILES") or record.get("ConnectivitySMILES") or record.get("CanonicalSMILES")
                need(bool(smiles), "PubChem record has no SMILES")
                entries.append({"smiles": smiles, "source": {"provider": "pubchem", "source_id": record["CID"],
                    "source_url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{record['CID']}",
                    "query_id": query, "property_query_id": prop_query, "source_kind": "database_record"}})
        return entries, truncated


def discover_component(component, client):
    inp = component["input"]
    inputs = inp["items"] if inp["mode"] == "list" else [inp]
    cap = component["max_candidates"]
    accepted, rejected, truncated = {}, [], False
    database_input = any(entry["mode"] != "smiles" for entry in inputs)
    for entry in inputs:
        if entry["mode"] == "smiles":
            records = [{"smiles": entry["value"], "source": {"source_kind": "user_supplied", "input": entry}}]
            limited = False
        else:
            records, limited = client.resolve(entry, max(cap * 20, 100))
        truncated |= limited
        aromatic_only = (entry.get("mode") == "class" and entry.get("value") == "aromatic_primary_diamine")
        for record in records:
            try:
                smiles = validate_monomer(record["smiles"], component["role"], aromatic=aromatic_only)
            except ValueError as error:
                rejected.append({"stage": "monomer_validation", "input": record, "reason": str(error)})
                continue
            if smiles in accepted:
                accepted[smiles]["provenance"].append(record["source"])
            else:
                accepted[smiles] = {"id": "S-" + digest(smiles)[:20], "smiles": smiles,
                                    "role": component["role"], "provenance": [record["source"]]}
    candidates = list(accepted.values())
    if len(candidates) > cap:
        truncated = True
        if database_input:
            candidates = select_diverse(candidates, cap)
        else:
            candidates = candidates[:cap]
    return candidates, rejected, truncated
