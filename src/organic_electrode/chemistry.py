"""Explicit graph edits for AB imidization with NH/CH computational caps."""
from collections import Counter
from itertools import product

from rdkit import Chem
from rdkit.Chem import AllChem, rdMolDescriptors
from rdkit.Chem.Scaffolds import MurckoScaffold

from .common import digest, need, WorkflowError

ANHYDRIDE = Chem.MolFromSmarts("[#6;R](=[#8])~[#8;R]~[#6;R](=[#8])")
AMINE = Chem.MolFromSmarts("[N;X3;H2;+0]-[#6]")
DEACTIVATED = Chem.MolFromSmarts("[N]-[C,S,P](=[O,S,N])")
MODEL = "ab-nh-ch-capped-v1"
REACTION = "dianhydride-diamine-imidization-v1"


def molecule(smiles):
    mol = Chem.MolFromSmiles(smiles)
    need(mol is not None, "invalid_smiles")
    mol = Chem.RemoveHs(mol)
    need(len(Chem.GetMolFrags(mol)) == 1, "salt_or_multiple_fragments")
    need(Chem.GetFormalCharge(mol) == 0 and all(a.GetFormalCharge() == 0 for a in mol.GetAtoms()),
         "charged_structure_not_supported")
    need(not any(a.GetNumRadicalElectrons() for a in mol.GetAtoms()), "radical_not_supported")
    need(not any(a.GetAtomicNum() == 0 or a.GetIsotope() for a in mol.GetAtoms()), "dummy_or_isotope_not_supported")
    for atom in mol.GetAtoms():
        atom.SetAtomMapNum(0)
    return mol


def canonical(mol):
    mol = Chem.Mol(mol)
    for atom in mol.GetAtoms():
        atom.SetAtomMapNum(0)
    return Chem.MolToSmiles(mol, isomericSmiles=True)


def sites(mol, role):
    if role == "dianhydride":
        rings = [set(r) for r in mol.GetRingInfo().AtomRings() if len(r) in {5, 6}]
        found = {}
        for c1, o1, bridge, c2, o2 in mol.GetSubstructMatches(ANHYDRIDE):
            if any({c1, bridge, c2} <= ring for ring in rings):
                found[bridge] = (min(c1, c2), bridge, max(c1, c2))
        result = sorted(found.values())
        need(len(result) == 2, "expected_two_five_or_six_membered_anhydrides")
        need(set(result[0]).isdisjoint(result[1]), "overlapping_anhydrides")
        return result
    need(role == "diamine", "unsupported_role")
    blocked = {match[0] for match in mol.GetSubstructMatches(DEACTIVATED)}
    result = sorted({(n, c) for n, c in mol.GetSubstructMatches(AMINE) if n not in blocked})
    need(len(result) == 2, "expected_two_carbon_bound_primary_amines")
    need(len({atom for pair in result for atom in pair}) == 4, "overlapping_amine_sites")
    return result


def validate_monomer(smiles, role, aromatic=False):
    mol = molecule(smiles)
    positions = sites(mol, role)
    if aromatic:
        need(role == "diamine" and all(mol.GetAtomWithIdx(c).GetIsAromatic() for _, c in positions),
             "not_aromatic_primary_diamine")
    return canonical(mol)


def atom_counts(mol):
    return Counter(a.GetSymbol() for a in Chem.AddHs(mol).GetAtoms())


def scaffold(smiles):
    mol = molecule(smiles)
    ring = MurckoScaffold.MurckoScaffoldSmiles(mol=mol)
    if ring:
        return "ring:" + ring
    # All acyclic structures share one conservative family, rather than optimistic per-molecule folds.
    return "acyclic"


def construct(a_smiles, b_smiles, max_products=32):
    a, b = molecule(a_smiles), molecule(b_smiles)
    aa, bb = sites(a, "dianhydride"), sites(b, "diamine")
    Chem.Kekulize(a, clearAromaticFlags=True)
    Chem.Kekulize(b, clearAromaticFlags=True)
    need(type(max_products) is int and max_products > 0, "invalid_product_limit")
    expected = atom_counts(a) + atom_counts(b)
    expected["H"] -= 2
    expected["O"] -= 2
    expected = +expected
    unique = {}
    offset = a.GetNumAtoms()
    for ai, bi in product(range(2), repeat=2):
        rw = Chem.RWMol(Chem.CombineMols(a, b))
        for atom in rw.GetAtoms():
            atom.SetAtomMapNum(atom.GetIdx() + 1)
        n, carbon = (i + offset for i in bb[bi])
        removed_n, capped_carbon = (i + offset for i in bb[1 - bi])
        c1, bridge, c2 = aa[ai]
        cap1, cap_bridge, cap2 = aa[1 - ai]
        cap_atom = Chem.Atom(7)
        cap_atom.SetNumExplicitHs(1)
        cap_atom.SetNoImplicit(True)
        cap_atom.SetAtomMapNum(a.GetNumAtoms() + b.GetNumAtoms() + 1)
        cap_n = rw.AddAtom(cap_atom)
        for carbonyl, nitrogen in ((c1, n), (c2, n), (cap1, cap_n), (cap2, cap_n)):
            rw.AddBond(carbonyl, nitrogen, Chem.BondType.SINGLE)
        rw.GetAtomWithIdx(n).SetNumExplicitHs(0)
        rw.GetAtomWithIdx(n).SetNoImplicit(True)
        # Preserve the carbon substituents and add exactly the H replacing terminal NH2.
        old_h = rw.GetAtomWithIdx(capped_carbon).GetTotalNumHs()
        rw.GetAtomWithIdx(capped_carbon).SetNumExplicitHs(old_h + 1)
        rw.GetAtomWithIdx(capped_carbon).SetNoImplicit(True)
        deleted = [bridge, cap_bridge, removed_n]
        for index in sorted(deleted, reverse=True):
            rw.RemoveAtom(index)
        built = rw.GetMol()
        Chem.SanitizeMol(built)
        Chem.AssignStereochemistry(built, cleanIt=True, force=True)
        need(atom_counts(built) == expected, "element_balance_failed")
        need(len(Chem.GetMolFrags(built)) == 1 and Chem.GetFormalCharge(built) == 0, "invalid_product")
        need(not any(x.GetNumRadicalElectrons() for x in built.GetAtoms()), "product_radical")
        key = canonical(built)
        path = {"a_site": ai, "b_site": bi, "retained_amine_map": n + 1,
                "deleted_atom_maps": [i + 1 for i in deleted], "ch_carbon_map": capped_carbon + 1,
                "nh_nitrogen_map": cap_atom.GetAtomMapNum(), "mapped_product_smiles": Chem.MolToSmiles(built)}
        if key in unique:
            unique[key]["attachment_maps"].append(path)
        else:
            unique[key] = {"id": "M-" + digest({"smiles": key, "model": MODEL})[:20],
                           "product_smiles": key, "formula": rdMolDescriptors.CalcMolFormula(built),
                           "attachment_maps": [path], "model": MODEL, "feasibility_status": "virtual_unverified",
                           "unspecified_stereo": len([s for s in Chem.FindPotentialStereo(built)
                                                      if str(s.specified) == "Unspecified"])}
    rows = sorted(unique.values(), key=lambda r: r["id"])
    return rows[:max_products], len(rows) > max_products


def geometry(smiles, num_conformers=10, seed=12020):
    import numpy as np
    mol = Chem.AddHs(molecule(smiles))
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    params.numThreads = 1
    ids = list(AllChem.EmbedMultipleConfs(mol, numConfs=num_conformers, params=params))
    need(bool(ids), "embedding_failed")
    need(AllChem.MMFFHasAllMoleculeParams(mol), "mmff_parameters_missing")
    energies = AllChem.MMFFOptimizeMoleculeConfs(mol, numThreads=1, maxIters=1000, mmffVariant="MMFF94s")
    valid = [(energy, cid) for cid, (status, energy) in zip(ids, energies) if status == 0 and np.isfinite(energy)]
    need(bool(valid), "forcefield_not_converged")
    energy, cid = min(valid)
    xyz = mol.GetConformer(cid).GetPositions()
    need(np.isfinite(xyz).all(), "nonfinite_coordinates")
    for i in range(len(xyz)):
        for j in range(i):
            need(np.linalg.norm(xyz[i] - xyz[j]) > 0.55, "severe_atom_overlap")
    selected = Chem.Mol(mol)
    selected.RemoveAllConformers()
    selected.AddConformer(Chem.Conformer(mol.GetConformer(cid)), assignId=True)
    # Explicitly preserve input stereo specification; do not infer stereoisomers from coordinates.
    need(canonical(Chem.RemoveHs(selected)) == canonical(molecule(smiles)), "geometry_graph_mismatch")
    return selected, {"forcefield": "MMFF94s", "energy_kcal_mol": energy, "seed": seed,
                      "embedded": len(ids), "converged": len(valid), "conformer_search_complete": False}
