"""Chemistry helpers and backward-compatible entry points for reaction templates.

The generic construction engine lives in ``templates.py``; the historical
dianhydride-diamine API is preserved as the default built-in template.
"""
from collections import Counter

from rdkit import Chem
from rdkit.Chem import AllChem, rdMolDescriptors
from rdkit.Chem.Scaffolds import MurckoScaffold

from . import templates as _templates
from .common import need

ANHYDRIDE = Chem.MolFromSmarts("[#6;R](=[#8])~[#8;R]~[#6;R](=[#8])")
AMINE = Chem.MolFromSmarts("[N;X3;H2;+0]-[#6]")
DEACTIVATED = Chem.MolFromSmarts("[N]-[C,S,P](=[O,S,N])")
MODEL = "ab-nh-ch-capped-v1"
REACTION = "dianhydride-diamine-imidization-v1"
DEFAULT_TEMPLATE_ID = REACTION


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


def atom_counts(mol):
    return Counter(a.GetSymbol() for a in Chem.AddHs(mol).GetAtoms())


def scaffold(smiles):
    mol = molecule(smiles)
    ring = MurckoScaffold.MurckoScaffoldSmiles(mol=mol)
    if ring:
        return "ring:" + ring
    # All acyclic structures share one conservative family, rather than optimistic per-molecule folds.
    return "acyclic"


def template_or_default(template=None):
    return template if template is not None else _templates.default_template()


def sites(mol, role, template=None):
    """Return named reactive-site atom maps for each applicable site."""
    definition = template_or_default(template)
    _, spec = _templates.role_spec(definition, role)
    return _templates.find_sites(mol, spec, definition)


def validate_monomer(smiles, role, aromatic=False, template=None):
    return _templates.validate_monomer(smiles, role, template_or_default(template), aromatic=aromatic)


def construct(a_smiles, b_smiles, max_products=32, template=None):
    return _templates.construct(a_smiles, b_smiles, template_or_default(template), max_products=max_products)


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
