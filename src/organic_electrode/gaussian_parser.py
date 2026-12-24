"""Read Gaussian optimization status, frontier orbitals and restart geometries."""
from bisect import bisect_right
import math
import re

ROUTE = "#p B3LYP/Def2SVP Opt=(MaxCycles=200) SCF=(XQC,MaxCycle=512) Integral=UltraFine NoSymm EmpiricalDispersion=GD3BJ SCRF=(SMD,Solvent=Water)"
HARTREE_TO_EV = 27.211386245988
NORMAL_TERMINATION = re.compile(r"Normal termination of Gaussian(?:\s+\d+)?", re.I)
ID_PATTERN = r"NTCDA-\d{3,4}"
SCF = re.compile(r"^[ \t]*SCF Done:\s+E\(([^)]+)\)\s*=", re.MULTILINE | re.I)
NUMBER = r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[DEde][+-]?\d+)?"
# Match fields even where fixed-width Gaussian output joins adjacent negative values.
ENERGY = re.compile(r"[+-]?(?:\d+\.\d*|\.\d+)(?:[DEde][+-]?\d+)?|\*+")
ORBITAL = re.compile(r"^[ \t]*(Alpha|Beta)\s+(occ\.|virt\.)\s+eigenvalues\s*--\s*(.*)$", re.I)
ROUTE_HEADER = re.compile(r"^[ \t]*#(?:[pnt])?\s+\S", re.MULTILINE | re.I)
DASHES = re.compile(r"^[ \t]*-{4,}[ \t]*$", re.MULTILINE)
TERMINATION = re.compile(r"^[ \t]*(Normal termination of Gaussian|Error termination via Lnk1e)", re.M | re.I)
CONVERGED = re.compile(r"^[ \t]*(?:Optimization completed\b|(?:--[ \t]*)?Stationary point found\b)", re.M | re.I)
STEP_LIMIT = re.compile(r"Number of (?:optimization )?steps exceeded|"
                        r"Maximum number of optimization (?:cycles|steps) (?:exceeded|reached)", re.I)
ORIENTATION = re.compile(r"^[ \t]*(?:Standard|Input|Z-Matrix) orientation:[ \t]*$", re.M | re.I)
GEOMETRY_ROW = re.compile(rf"[ \t]*(\d+)\s+(\d+)\s+(-?\d+)\s+({NUMBER})\s+({NUMBER})\s+({NUMBER})[ \t]*")


def decimal(value):
    return float(value.upper().replace("D", "E"))


def normalized_route(route):
    # Printing level has no effect on the electronic-structure method.
    return re.sub(r"\s+", "", re.sub(r"^\s*#[pnt]?\s+", "", route, flags=re.I)).casefold()


def same_geometry(first, second, tolerance=3e-5):
    if [row[0] for row in first] != [row[0] for row in second]:
        return False
    return all(abs(math.dist(first[i][1:], first[j][1:]) - math.dist(second[i][1:], second[j][1:])) <= tolerance
               for i in range(len(first)) for j in range(i))


def orientations(job, atom_count):
    for marker in ORIENTATION.finditer(job):
        stop = marker.end()
        for _ in range(atom_count + 8):
            stop = job.find("\n", stop + 1)
            if stop == -1:
                stop = len(job)
                break
        lines = job[marker.end():stop].split("\n")
        dividers = [i for i, line in enumerate(lines[:8]) if DASHES.fullmatch(line)]
        if len(dividers) < 2:
            continue
        start = dividers[1] + 1
        if start + atom_count >= len(lines) or not DASHES.fullmatch(lines[start + atom_count]):
            continue
        atoms = []
        for index, line in enumerate(lines[start:start + atom_count], 1):
            match = GEOMETRY_ROW.fullmatch(line)
            if match is None or int(match[1]) != index or int(match[2]) <= 0:
                break
            coords = [decimal(match[n]) for n in (4, 5, 6)]
            if not all(map(math.isfinite, coords)):
                break
            atoms.append((int(match[2]), *coords))
        if len(atoms) == atom_count:
            yield marker.start(), atoms


def orbital_blocks(segment):
    """Return the last contiguous Alpha listing, conserving Gaussian's orbital order."""
    blocks = []
    current = []
    for line in segment.splitlines():
        row = ORBITAL.fullmatch(line)
        if row:
            current.append(row)
        elif current and line.strip():
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    if not blocks:
        return "frontier_orbitals_missing", None
    for block in reversed(blocks):
        occup, virtual = [], []
        for row in block:
            if row[1].casefold() == "beta":
                return "spin_resolved_orbitals", None
            if ENERGY.sub("", row[3]).strip():
                return "unreadable_orbital_energy", None
            values = [decimal(value) if "*" not in value else None for value in ENERGY.findall(row[3])]
            if row[2].casefold() == "occ.":
                if virtual:
                    occup, virtual = [], []
                occup.extend(values)
            else:
                virtual.extend(values)
        if occup and virtual:
            if occup[-1] is None or virtual[0] is None:
                return "unreadable_frontier_orbital", None
            return "ok", (occup[-1], virtual[0])
    return "frontier_orbitals_missing", None


def parse(text, identifier, atom_count, recover=False, expected_route=ROUTE, expected_elements=None):
    """Classify one optimization log; optionally recover a verified restart frame."""
    text = text.replace("\r\n", "\n")
    headers = list(ROUTE_HEADER.finditer(text))
    endings = list(TERMINATION.finditer(text))
    termination = endings[-1][1] if endings else ""
    tail = text.rstrip().rsplit("\n", 1)[-1].lstrip()
    normal_match = NORMAL_TERMINATION.match(tail)
    normal = bool(normal_match)
    detail = {"termination": normal_match.group(0) if normal else termination}
    if termination.casefold().startswith("normal") and not normal:
        return "normal_termination_not_at_end", detail
    if endings and len(endings) != 1:
        return "multiple_terminations", detail
    if not headers:
        return "route_missing", detail
    if len(headers) != 1:
        return "multiple_route_sections", detail
    end = DASHES.search(text, headers[0].end())
    if end is None:
        return "route_incomplete", detail
    route = text[headers[0].start():end.start()]
    if normalized_route(route) != normalized_route(expected_route):
        detail.update(route_warning="route_differs_from_template", observed_route=" ".join(route.split()))
        return "route_mismatch", detail
    if endings and endings[-1].start() <= end.end():
        return "termination_before_route_end", detail
    job = text[end.end():endings[-1].start() if endings else None]
    if not re.search(rf"^[ \t]*{re.escape(identifier)}[ \t]*$", job, re.MULTILINE):
        return "title_mismatch", detail
    states = re.findall(r"Charge\s*=\s*(-?\d+)\s+Multiplicity\s*=\s*(\d+)", job)
    if set(states) != {("0", "1")}:
        return "charge_or_multiplicity_mismatch", detail
    counts = set(map(int, re.findall(r"\bNAtoms=\s*(\d+)", job)))
    if counts != {atom_count}:
        return "atom_count_mismatch", dict(detail, observed_atom_count=" ".join(map(str, sorted(counts))))
    if expected_elements is not None:
        frames = list(orientations(job, atom_count))
        if not frames or [row[0] for row in frames[-1][1]] != expected_elements:
            return "element_order_mismatch", detail
    if not endings:
        return "unfinished_or_truncated", detail
    done = list(CONVERGED.finditer(job))
    scfs = list(SCF.finditer(job))
    if not done and STEP_LIMIT.search(job):
        if recover:
            if not scfs or not scfs[-1][1].upper().startswith("R"):
                return "optimization_restart_frame_missing", detail
            prefix = job[:scfs[-1].start()]
            frames = list(orientations(prefix, atom_count))
            if not frames or ORIENTATION.search(prefix, frames[-1][0] + 1):
                return "optimization_restart_frame_missing", detail
            detail["coordinates"] = frames[-1][1]
        return "opt_step_limit", detail
    if not normal:
        return "gaussian_error", detail
    if not done:
        return "optimization_not_confirmed", detail
    if not scfs:
        return "scf_missing", detail
    anchors = [i for i, scf in enumerate(scfs) if scf.start() < done[-1].start()]
    if not anchors:
        return "scf_missing_before_optimization", detail
    anchor = anchors[-1]
    final = len(scfs) - 1

    if final != anchor:
        frames = list(orientations(job, atom_count))
        starts = [frame[0] for frame in frames]
        old = bisect_right(starts, scfs[anchor].start()) - 1
        new = bisect_right(starts, scfs[final].start()) - 1
        if old < 0 or new < 0 or not same_geometry(frames[old][1], frames[new][1]):
            return "post_optimization_geometry_unverified", detail

    final_scf = scfs[final]
    if not final_scf[1].upper().startswith("R"):
        return "nonrestricted_scf", detail
    status, values = orbital_blocks(job[final_scf.end():])
    if status == "frontier_orbitals_missing" and final != anchor:
        # Printing can occur only at the optimizer SCF, even when Gaussian repeats
        # the calculation at exactly the same verified geometry.
        if scfs[anchor][1].casefold() != final_scf[1].casefold():
            return "post_optimization_scf_method_changed", detail
        status, values = orbital_blocks(job[scfs[anchor].end():scfs[anchor + 1].start()])
    if status != "ok":
        return status, detail
    homo, lumo = values
    if not math.isfinite(homo) or not math.isfinite(lumo) or lumo <= homo:
        return "nonpositive_or_invalid_gap", detail
    return "accepted", dict(detail, homo_hartree=homo, lumo_hartree=lumo, gap_ev=(lumo - homo) * HARTREE_TO_EV)
