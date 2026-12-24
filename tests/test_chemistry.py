import pytest
from rdkit import Chem
from organic_electrode.chemistry import construct, molecule, atom_counts, geometry, canonical, sites
from conftest import PMDA, NTCDA, BTDA


@pytest.mark.parametrize("a", [PMDA, NTCDA, BTDA])
@pytest.mark.parametrize("b", ["NCCN", "Nc1ccc(N)cc1", "Nc1ncc(N)cc1", "NCC(C)N"])
def test_multiple_monomers_conserve_elements_and_caps(a, b):
    products, truncated = construct(a, b)
    assert products and not truncated
    expected = atom_counts(molecule(a)) + atom_counts(molecule(b))
    expected["H"] -= 2
    expected["O"] -= 2
    for product in products:
        mol = molecule(product["product_smiles"])
        assert atom_counts(mol) == expected
        for path in product["attachment_maps"]:
            mapped = Chem.MolFromSmiles(path["mapped_product_smiles"])
            by_map = {a.GetAtomMapNum(): a for a in mapped.GetAtoms()}
            assert not set(path["deleted_atom_maps"]) & by_map.keys()
            assert by_map[path["nh_nitrogen_map"]].GetTotalNumHs() == 1
            assert by_map[path["retained_amine_map"]].GetTotalNumHs() == 0
            assert by_map[path["ch_carbon_map"]].GetAtomicNum() == 6


def test_original_ntcda001_exact_graph():
    rows, _ = construct(NTCDA, "NCCN")
    assert len(rows) == 1
    assert rows[0]["product_smiles"] == canonical(molecule("CCN1C(=O)c2ccc3c4c(ccc(c24)C1=O)C(=O)NC3=O"))
    assert rows[0]["formula"] == "C16H10N2O4"
    assert len(rows[0]["attachment_maps"]) == 4


def test_pmda_formula_and_non_equivalent_directions():
    assert construct(PMDA, "NCCN")[0][0]["formula"] == "C12H8N2O4"
    assert len(construct(NTCDA, "NCC(C)N")[0]) == 2


@pytest.mark.parametrize("bad", ["NCC", "NCC(N)CN", "NC(=O)CC(=O)N", "[NH3+]CCN.[Cl-]", "[CH2]N", "NC(N)c1ccccc1"])
def test_reject_inappropriate_amines(bad):
    with pytest.raises(ValueError):
        construct(NTCDA, bad)


def test_geometry_is_finite_and_preserves_graph():
    row = construct(PMDA, "NCCN")[0][0]
    mol, status = geometry(row["product_smiles"], 2)
    assert mol.GetConformer().Is3D()
    assert canonical(Chem.RemoveHs(mol)) == row["product_smiles"]
    assert status["converged"] > 0
