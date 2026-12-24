from organic_electrode.config import QUANTUM, route
from organic_electrode.gaussian_parser import parse, ROUTE, normalized_route


def gaussian_log(identifier, elements, coords, gap=2.0, route=ROUTE, completed=True):
    lines = [route, " ----------------", identifier, " Charge = 0 Multiplicity = 1", f" NAtoms= {len(elements)}",
             " Standard orientation:", " ----------------", " Center Atomic Atomic Coordinates", " Number Number Type X Y Z", " ----------------"]
    for i, (z, xyz) in enumerate(zip(elements, coords), 1):
        lines.append(f" {i} {z} 0 {xyz[0]:.8f} {xyz[1]:.8f} {xyz[2]:.8f}")
    lines += [" ----------------", " SCF Done: E(RB3LYP) = -100.0 A.U.",
              " Alpha occ. eigenvalues -- -0.30000000 -0.20000000",
              f" Alpha virt. eigenvalues -- {-0.2+gap/27.211386245988:.8f} 0.50000000"]
    if completed:
        lines += [" Optimization completed.", " Normal termination of Gaussian 16"]
    else:
        lines += [" Number of steps exceeded", " Error termination via Lnk1e"]
    return "\n".join(lines) + "\n"


def test_accept_and_reject_protocol_elements_and_truncation():
    assert normalized_route(ROUTE) == normalized_route(route(QUANTUM))
    text = gaussian_log("M-test", [6, 1], [(0,0,0),(1,0,0)])
    status, result = parse(text, "M-test", 2, expected_elements=[6,1])
    assert status == "accepted" and abs(result["gap_ev"]-2)<1e-5
    assert parse(text, "M-test", 2, expected_route="#p HF/STO-3G")[0] == "route_mismatch"
    assert parse(text, "M-test", 2, expected_elements=[1,6])[0] == "element_order_mismatch"
    assert parse(text.replace("Normal termination of Gaussian 16", ""), "M-test", 2)[0] == "unfinished_or_truncated"
    assert parse(text, "M-other", 2)[0] == "title_mismatch"


def test_recover_step_limit_geometry():
    text = gaussian_log("M-test", [6,1], [(0,0,0),(1,0,0)], completed=False)
    status, data = parse(text, "M-test", 2, recover=True)
    assert status == "opt_step_limit" and len(data["coordinates"]) == 2


def test_accepts_gaussian_09_and_rejects_duplicate_terminations():
    text = gaussian_log("M-test", [6, 1], [(0, 0, 0), (1, 0, 0)]).replace(
        "Normal termination of Gaussian 16", "Normal termination of Gaussian 09")
    status, result = parse(text, "M-test", 2, expected_elements=[6, 1])
    assert status == "accepted" and result["termination"] == "Normal termination of Gaussian 09"
    duplicated = text + " Normal termination of Gaussian 09\n"
    assert parse(duplicated, "M-test", 2)[0] == "multiple_terminations"
