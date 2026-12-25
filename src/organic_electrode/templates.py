"""Declarative reaction template validation and deterministic RDKit construction.

Templates are data, never code: a JSON document declares reactive-site SMARTS,
named site atoms, atom-edit operations, capping operations and the expected
element balance. The engine validates every template before use and raises
explicit errors instead of guessing chemistry.
"""
import json
import re
from collections import Counter
from itertools import product
from pathlib import Path

from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

from .common import WorkflowError, digest, need, read_json

TEMPLATE_DIR = Path(__file__).resolve().parent / "template_data"
DEFAULT_TEMPLATE_ID = "dianhydride-diamine-imidization-v1"
SCHEMA_VERSION = "0.1"
TOP_KEYS = {"schema_version", "template_id", "model_id", "title", "roles", "coupling", "capping",
            "formula_delta", "trace", "validation_examples", "notes"}
ROLE_KEYS = {"label", "site_smarts", "site_atoms", "required_sites", "constraints", "class_queries"}
CONSTRAINT_KEYS = {"disjoint_sites", "ring_atoms", "ring_sizes", "exclude_smarts"}
OP_TYPES = {"bond", "delete_atom", "add_atom", "set_hydrogens", "add_hydrogens"}
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
ATOM_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ELEMENT = re.compile(r"[A-Z][a-z]?")


class TemplateError(WorkflowError):
    pass


def _check(condition, message):
    if not condition:
        raise TemplateError(message)


def _smarts(pattern, where):
    _check(isinstance(pattern, str) and pattern.strip(), f"{where}: SMARTS must be a non-empty string")
    mol = Chem.MolFromSmarts(pattern)
    _check(mol is not None, f"{where}: invalid SMARTS {pattern!r}")
    return mol


def _element_delta(value, where):
    _check(isinstance(value, dict), f"{where}: must be an object mapping element symbols to integers")
    result = {}
    for element, amount in value.items():
        _check(isinstance(element, str) and ELEMENT.fullmatch(element), f"{where}: invalid element {element!r}")
        _check(Chem.GetPeriodicTable().GetAtomicNumber(element) > 0, f"{where}: unknown element {element!r}")
        _check(type(amount) is int, f"{where}: deltas must be integers")
        if amount:
            result[element] = amount
    return result


def _validate_selector(selector, role_atoms, mode, added_ids, where):
    """Validate a selector for coupling, capping (mode=role side) or trace."""
    _check(isinstance(selector, str) and selector, f"{where}: selector must be a non-empty string")
    parts = selector.split(".")
    if selector.startswith("add."):
        _check(len(parts) == 2 and parts[1] in added_ids, f"{where}: unknown added atom selector {selector!r}")
        return
    if mode == "trace":
        _check(len(parts) == 3 and parts[0] in {"a", "b"} and parts[1] in {"coupled", "unused"}
               and parts[2] in role_atoms[parts[0]],
               f"{where}: invalid trace selector {selector!r}")
        return
    if mode in {"a", "b"}:
        _check(len(parts) == 2 and parts[0] == mode and parts[1] in role_atoms[mode],
               f"{where}: capping selector {selector!r} must reference role {mode} site atoms {sorted(role_atoms[mode])}")
        return
    if parts[0] in {"a", "b"}:
        _check(len(parts) == 2 and parts[1] in role_atoms[parts[0]],
               f"{where}: unknown site atom in selector {selector!r}")
        return
    raise TemplateError(f"{where}: unsupported selector {selector!r}")


def _validate_operations(operations, role_atoms, where, capping_role=None):
    _check(isinstance(operations, list), f"{where}: operations must be a list")
    added = set()
    for index, operation in enumerate(operations):
        label = f"{where}[{index}]"
        _check(isinstance(operation, dict), f"{label}: operation must be an object")
        kind = operation.get("op")
        _check(kind in OP_TYPES, f"{label}: unsupported op {kind!r}; allowed: {sorted(OP_TYPES)}")
        if kind == "bond":
            _check(set(operation) == {"op", "between", "order"}, f"{label}: bond requires only between and order")
            targets = operation["between"]
            _check(isinstance(targets, list) and len(targets) == 2 and targets[0] != targets[1],
                   f"{label}: bond.between must list two distinct selectors")
            for target in targets:
                _validate_selector(target, role_atoms, capping_role, added, label)
            _check(operation["order"] in {1, 2, 3}, f"{label}: bond order must be 1, 2 or 3")
        elif kind == "delete_atom":
            _check(set(operation) == {"op", "target"}, f"{label}: delete_atom requires only target")
            _validate_selector(operation["target"], role_atoms, capping_role, added, label)
        elif kind == "add_atom":
            _check(set(operation) == {"op", "id", "element", "hydrogens", "bonds"},
                   f"{label}: add_atom requires id, element, hydrogens and bonds")
            identifier = operation["id"]
            _check(isinstance(identifier, str) and ATOM_NAME.fullmatch(identifier) and identifier not in added,
                   f"{label}: invalid or duplicate added atom id {identifier!r}")
            _check(isinstance(operation["element"], str) and ELEMENT.fullmatch(operation["element"])
                   and Chem.GetPeriodicTable().GetAtomicNumber(operation["element"]) > 0,
                   f"{label}: invalid element {operation.get('element')!r}")
            _check(type(operation["hydrogens"]) is int and operation["hydrogens"] >= 0,
                   f"{label}: hydrogens must be a non-negative integer")
            _check(isinstance(operation["bonds"], list), f"{label}: bonds must be a list")
            for bond in operation["bonds"]:
                _check(isinstance(bond, dict) and set(bond) == {"to", "order"},
                       f"{label}: each bond must have to and order")
                _validate_selector(bond["to"], role_atoms, capping_role, added, label)
                _check(bond["order"] in {1, 2, 3}, f"{label}: bond order must be 1, 2 or 3")
            added.add(identifier)
        elif kind == "set_hydrogens":
            _check(set(operation) == {"op", "target", "count"}, f"{label}: set_hydrogens requires target and count")
            _validate_selector(operation["target"], role_atoms, capping_role, added, label)
            _check(type(operation["count"]) is int and operation["count"] >= 0,
                   f"{label}: count must be a non-negative integer")
        elif kind == "add_hydrogens":
            _check(set(operation) == {"op", "target", "delta"}, f"{label}: add_hydrogens requires target and delta")
            _validate_selector(operation["target"], role_atoms, capping_role, added, label)
            _check(type(operation["delta"]) is int, f"{label}: delta must be an integer")
    return added


def validate_template_dict(data):
    """Validate and normalize a declarative template document."""
    _check(isinstance(data, dict), "Template must be a JSON object")
    _check(not data.keys() - TOP_KEYS, f"Unknown template fields: {sorted(data.keys() - TOP_KEYS)}")
    _check(data.get("schema_version") == SCHEMA_VERSION,
           f"Supported template schema_version is {SCHEMA_VERSION}")
    template_id = data.get("template_id")
    model_id = data.get("model_id")
    _check(isinstance(template_id, str) and IDENTIFIER.fullmatch(template_id), "Invalid template_id")
    _check(isinstance(model_id, str) and IDENTIFIER.fullmatch(model_id), "Invalid model_id")
    roles = data.get("roles")
    _check(isinstance(roles, dict) and set(roles) == {"a", "b"}, "roles must contain exactly slots a and b")
    role_atoms, labels = {}, {}
    normalized_roles = {}
    for side in ("a", "b"):
        role = roles[side]
        label = f"roles.{side}"
        _check(isinstance(role, dict), f"{label}: must be an object")
        _check(not role.keys() - ROLE_KEYS, f"{label}: unknown fields {sorted(role.keys() - ROLE_KEYS)}")
        _check(isinstance(role.get("label"), str) and IDENTIFIER.fullmatch(role["label"]),
               f"{label}: label must be an identifier")
        labels[side] = role["label"]
        pattern = _smarts(role.get("site_smarts"), f"{label}.site_smarts")
        site_atoms = role.get("site_atoms")
        _check(isinstance(site_atoms, dict) and site_atoms, f"{label}.site_atoms must be a non-empty object")
        indices = []
        for name, index in site_atoms.items():
            _check(isinstance(name, str) and ATOM_NAME.fullmatch(name), f"{label}: invalid atom name {name!r}")
            _check(type(index) is int and 0 <= index < pattern.GetNumAtoms(),
                   f"{label}.site_atoms.{name}: index {index!r} outside SMARTS atom count {pattern.GetNumAtoms()}")
            indices.append(index)
        _check(len(set(indices)) == len(indices), f"{label}.site_atoms indices must be unique")
        required = role.get("required_sites")
        _check(type(required) is int and required >= 1, f"{label}.required_sites must be a positive integer")
        constraints = role.get("constraints") or {}
        _check(isinstance(constraints, dict), f"{label}.constraints must be an object")
        _check(not constraints.keys() - CONSTRAINT_KEYS,
               f"{label}.constraints has unknown fields {sorted(constraints.keys() - CONSTRAINT_KEYS)}")
        _check(isinstance(constraints.get("disjoint_sites", True), bool), f"{label}: disjoint_sites must be boolean")
        ring_atoms = constraints.get("ring_atoms", [])
        ring_sizes = constraints.get("ring_sizes", [])
        _check(isinstance(ring_atoms, list) and all(name in site_atoms for name in ring_atoms),
               f"{label}: ring_atoms must reference site_atoms names")
        _check(isinstance(ring_sizes, list) and all(type(size) is int and size >= 3 for size in ring_sizes),
               f"{label}: ring_sizes must be integers >= 3")
        if ring_atoms:
            _check(bool(ring_sizes), f"{label}: ring_atoms requires ring_sizes")
        excludes = []
        for index, expression in enumerate(constraints.get("exclude_smarts", [])):
            _smarts(expression, f"{label}.constraints.exclude_smarts[{index}]")
            excludes.append(expression)
        class_queries = role.get("class_queries") or {}
        _check(isinstance(class_queries, dict), f"{label}.class_queries must be an object")
        normalized_queries = {}
        for name, spec in class_queries.items():
            _check(isinstance(name, str) and IDENTIFIER.fullmatch(name), f"{label}: invalid class query name {name!r}")
            _check(isinstance(spec, dict) and set(spec) == {"kind", "query"},
                   f"{label}.class_queries.{name} must contain kind and query")
            _check(spec["kind"] in {"smarts", "substructure"}, f"{label}.class_queries.{name}: unsupported kind")
            _smarts(spec["query"], f"{label}.class_queries.{name}.query")
            normalized_queries[name] = {"kind": spec["kind"], "query": spec["query"]}
        role_atoms[side] = set(site_atoms)
        normalized_roles[side] = {
            "label": role["label"], "site_smarts": role["site_smarts"],
            "site_atoms": dict(site_atoms), "required_sites": required,
            "constraints": {"disjoint_sites": constraints.get("disjoint_sites", True),
                            "ring_atoms": list(ring_atoms), "ring_sizes": list(ring_sizes),
                            "exclude_smarts": excludes},
            "class_queries": normalized_queries,
        }
    _check(labels["a"] != labels["b"], "roles.a.label and roles.b.label must differ")
    coupling = data.get("coupling")
    _check(isinstance(coupling, dict), "coupling must be an object")
    _check(not coupling.keys() - {"operations", "formula_delta"}, "coupling has unknown fields")
    coupling_added = _validate_operations(coupling.get("operations"), role_atoms, "coupling.operations")
    coupling_delta = _element_delta(coupling.get("formula_delta") or {}, "coupling.formula_delta")
    capping = data.get("capping") or {"a": [], "b": []}
    _check(isinstance(capping, dict) and set(capping) == {"a", "b"}, "capping must contain exactly a and b")
    normalized_capping, added_ids = {}, set(coupling_added)
    for side in ("a", "b"):
        operations = capping[side]
        _validate_operations(operations, role_atoms, f"capping.{side}", capping_role=side)
        for operation in operations:
            if operation["op"] == "add_atom":
                added_ids.add(operation["id"])
        normalized_capping[side] = operations
    formula_delta = _element_delta(data.get("formula_delta"), "formula_delta")
    trace = data.get("trace") or {}
    _check(isinstance(trace, dict), "trace must be an object")
    for field, selector in trace.items():
        _check(isinstance(field, str) and ATOM_NAME.fullmatch(field), f"trace: invalid field name {field!r}")
        _validate_selector(selector, role_atoms, "trace", added_ids, f"trace.{field}")
    examples = data.get("validation_examples") or []
    _check(isinstance(examples, list), "validation_examples must be a list")
    normalized_examples = []
    for index, example in enumerate(examples):
        _check(isinstance(example, dict) and set(example) == {"a", "b", "expected_formula"},
               f"validation_examples[{index}] must contain a, b and expected_formula")
        _check(all(isinstance(example[key], str) and example[key] for key in ("a", "b", "expected_formula")),
               f"validation_examples[{index}] values must be non-empty strings")
        normalized_examples.append(dict(example))
    return {
        "schema_version": SCHEMA_VERSION,
        "template_id": template_id,
        "model_id": model_id,
        "title": data.get("title") or template_id,
        "roles": normalized_roles,
        "coupling": {"operations": coupling["operations"], "formula_delta": coupling_delta},
        "capping": normalized_capping,
        "formula_delta": formula_delta,
        "trace": dict(trace),
        "validation_examples": normalized_examples,
        "notes": data.get("notes") or "",
    }


def load_template_file(path, source=None):
    path = Path(path)
    try:
        data = read_json(path)
    except (OSError, json.JSONDecodeError) as error:
        raise TemplateError(f"Cannot read template {path}: {error}") from error
    template = validate_template_dict(data)
    return {"definition": template, "source": source or str(path), "digest": digest(template)}


def registry(user_files=()):
    """Load built-in templates plus validated user template files."""
    entries = {}
    for path in sorted(TEMPLATE_DIR.glob("*.json")):
        entry = load_template_file(path, f"builtin:{path.name}")
        entries[entry["definition"]["template_id"]] = entry
    for path, label in user_files:
        entry = load_template_file(path, label)
        template_id = entry["definition"]["template_id"]
        _check(template_id not in entries, f"Duplicate template_id: {template_id}")
        entries[template_id] = entry
    return entries


def builtin_templates():
    return {identifier: entry["definition"] for identifier, entry in registry().items()}


def default_template():
    templates = builtin_templates()
    _check(DEFAULT_TEMPLATE_ID in templates, "Default built-in template is missing")
    return templates[DEFAULT_TEMPLATE_ID]


def role_spec(template, role_label):
    for side in ("a", "b"):
        if template["roles"][side]["label"] == role_label:
            return side, template["roles"][side]
    known = [template["roles"][side]["label"] for side in ("a", "b")]
    raise TemplateError(f"Unsupported role {role_label!r} for template {template['template_id']}; available: {known}")


def molecule(smiles):
    mol = Chem.MolFromSmiles(smiles)
    _check(mol is not None, f"invalid_smiles: {smiles!r}")
    mol = Chem.RemoveHs(mol)
    _check(len(Chem.GetMolFrags(mol)) == 1, "salt_or_multiple_fragments")
    _check(Chem.GetFormalCharge(mol) == 0 and all(atom.GetFormalCharge() == 0 for atom in mol.GetAtoms()),
           "charged_structure_not_supported")
    _check(not any(atom.GetNumRadicalElectrons() for atom in mol.GetAtoms()), "radical_not_supported")
    _check(not any(atom.GetAtomicNum() == 0 or atom.GetIsotope() for atom in mol.GetAtoms()),
           "dummy_or_isotope_not_supported")
    for atom in mol.GetAtoms():
        atom.SetAtomMapNum(0)
    return mol


def canonical(mol):
    copy = Chem.Mol(mol)
    for atom in copy.GetAtoms():
        atom.SetAtomMapNum(0)
    return Chem.MolToSmiles(copy, isomericSmiles=True)


def atom_counts(mol):
    return Counter(atom.GetSymbol() for atom in Chem.AddHs(mol).GetAtoms())


def find_sites(mol, spec, template):
    pattern = Chem.MolFromSmarts(spec["site_smarts"])
    matches = mol.GetSubstructMatches(pattern, uniquify=True)
    excluded_atoms = set()
    for expression in spec["constraints"].get("exclude_smarts", []):
        exclude = Chem.MolFromSmarts(expression)
        for match in mol.GetSubstructMatches(exclude, uniquify=True):
            excluded_atoms.update(match)
    ring_atoms = spec["constraints"].get("ring_atoms", [])
    ring_sizes = set(spec["constraints"].get("ring_sizes", []))
    found = {}
    for match in matches:
        atom_set = frozenset(match)
        if atom_set & excluded_atoms:
            continue
        if ring_atoms:
            required = {match[spec["site_atoms"][name]] for name in ring_atoms}
            if not any(required <= set(ring) and (not ring_sizes or len(ring) in ring_sizes)
                       for ring in mol.GetRingInfo().AtomRings()):
                continue
        if atom_set in found:
            continue
        found[atom_set] = {name: match[index] for name, index in spec["site_atoms"].items()}
    result = sorted(found.values(), key=lambda site: tuple(sorted(site.items())))
    _check(len(result) == spec["required_sites"],
           f"{template['template_id']} role {spec['label']}: expected {spec['required_sites']} applicable sites, found {len(result)}")
    if spec["constraints"].get("disjoint_sites", True):
        used = set()
        for site in result:
            atoms = set(site.values())
            _check(not (atoms & used), f"{template['template_id']} role {spec['label']}: overlapping sites")
            used |= atoms
    return result


def validate_monomer(smiles, role_label, template=None, aromatic=False):
    template = template or default_template()
    _, spec = role_spec(template, role_label)
    mol = molecule(smiles)
    found = find_sites(mol, spec, template)
    if aromatic:
        _check(spec["label"] == "diamine" and "c" in spec["site_atoms"],
               "not_aromatic_primary_diamine")
        _check(all(mol.GetAtomWithIdx(site["c"]).GetIsAromatic() for site in found),
               "not_aromatic_primary_diamine")
    return canonical(mol)


class _AtomEdits:
    """Apply declarative atom operations on one combined RWMol without executing user code."""

    def __init__(self, rw, original_atoms):
        self.rw = rw
        self.next_map = original_atoms + 1
        self.added = {}
        self.added_maps = {}
        self.deleted_indices = []

    def resolve(self, selector, selectors):
        if selector in selectors:
            return selectors[selector]
        if selector.startswith("add."):
            identifier = selector[4:]
            _check(identifier in self.added, f"Unknown added atom selector {selector!r}")
            return self.added[identifier]
        raise TemplateError(f"Unknown selector {selector!r}")

    def apply(self, operations, selectors):
        for operation in operations:
            kind = operation["op"]
            if kind == "bond":
                first = self.resolve(operation["between"][0], selectors)
                second = self.resolve(operation["between"][1], selectors)
                bond_type = {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE, 3: Chem.BondType.TRIPLE}[operation["order"]]
                existing = self.rw.GetBondBetweenAtoms(first, second)
                if existing is not None:
                    existing.SetBondType(bond_type)
                else:
                    self.rw.AddBond(first, second, bond_type)
            elif kind == "delete_atom":
                self.deleted_indices.append(self.resolve(operation["target"], selectors))
            elif kind == "add_atom":
                atom = Chem.Atom(operation["element"])
                atom.SetNumExplicitHs(operation["hydrogens"])
                atom.SetNoImplicit(True)
                atom.SetAtomMapNum(self.next_map)
                index = self.rw.AddAtom(atom)
                self.added[operation["id"]] = index
                self.added_maps[operation["id"]] = self.next_map
                self.next_map += 1
                for bond in operation["bonds"]:
                    target = self.resolve(bond["to"], selectors)
                    bond_type = {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE, 3: Chem.BondType.TRIPLE}[bond["order"]]
                    self.rw.AddBond(index, target, bond_type)
            elif kind == "set_hydrogens":
                atom = self.rw.GetAtomWithIdx(self.resolve(operation["target"], selectors))
                atom.SetNumExplicitHs(operation["count"])
                atom.SetNoImplicit(True)
            elif kind == "add_hydrogens":
                atom = self.rw.GetAtomWithIdx(self.resolve(operation["target"], selectors))
                atom.UpdatePropertyCache(strict=False)
                total = atom.GetTotalNumHs(includeNeighbors=False) + operation["delta"]
                _check(total >= 0, f"Hydrogen count would become negative for {operation['target']!r}")
                atom.SetNumExplicitHs(total)
                atom.SetNoImplicit(True)
    def finalize_deletions(self):
        deleted = {}
        for index in self.deleted_indices:
            map_number = self.rw.GetAtomWithIdx(index).GetAtomMapNum()
            _check(index not in deleted, "Atom deleted twice")
            deleted[index] = map_number
        for index in sorted(deleted, reverse=True):
            self.rw.RemoveAtom(index)
        return [deleted[index] for index in sorted(deleted)]


def _expected_counts(first, second, delta):
    expected = atom_counts(first) + atom_counts(second)
    for element, amount in delta.items():
        expected[element] = expected.get(element, 0) + amount
        if expected[element] == 0:
            del expected[element]
    return expected


def _trace_map(selector, coupled_sites, unused_sites, offset, added_maps):
    parts = selector.split(".")
    if selector.startswith("add."):
        return added_maps[parts[1]]
    role, usage, name = parts
    site = (coupled_sites if usage == "coupled" else unused_sites)[role]
    return site[name] + (offset + 1 if role == "b" else 1)


def construct(a_smiles, b_smiles, template=None, max_products=32):
    template = template or default_template()
    _check(isinstance(template, dict) and template.get("schema_version") == SCHEMA_VERSION,
           "Template is not a validated template definition")
    a = molecule(a_smiles)
    b = molecule(b_smiles)
    role_a, role_b = template["roles"]["a"], template["roles"]["b"]
    sites_a = find_sites(a, role_a, template)
    sites_b = find_sites(b, role_b, template)
    Chem.Kekulize(a, clearAromaticFlags=True)
    Chem.Kekulize(b, clearAromaticFlags=True)
    _check(type(max_products) is int and max_products > 0, "invalid_product_limit")
    expected = _expected_counts(a, b, template["formula_delta"])
    offset = a.GetNumAtoms()
    unique = {}
    for ai, bi in product(range(len(sites_a)), range(len(sites_b))):
        try:
            rw = Chem.RWMol(Chem.CombineMols(a, b))
            for atom in rw.GetAtoms():
                atom.SetAtomMapNum(atom.GetIdx() + 1)
            edits = _AtomEdits(rw, a.GetNumAtoms() + b.GetNumAtoms())
            coupling_selectors = {}
            for name, index in sites_a[ai].items():
                coupling_selectors[f"a.{name}"] = index
            for name, index in sites_b[bi].items():
                coupling_selectors[f"b.{name}"] = index + offset
            edits.apply(template["coupling"]["operations"], coupling_selectors)
            other_a, other_b = 1 - ai, 1 - bi
            cap_a_selectors = {f"a.{name}": index for name, index in sites_a[other_a].items()}
            edits.apply(template["capping"]["a"], cap_a_selectors)
            cap_b_selectors = {f"b.{name}": index + offset for name, index in sites_b[other_b].items()}
            edits.apply(template["capping"]["b"], cap_b_selectors)
            deleted_maps = edits.finalize_deletions()
            built = rw.GetMol()
            Chem.SanitizeMol(built)
        except TemplateError:
            raise
        except Exception as error:
            raise TemplateError(f"Template {template['template_id']} failed at sites {ai},{bi}: {error}") from error
        _check(len(Chem.GetMolFrags(built)) == 1, "invalid_product: disconnected")
        _check(Chem.GetFormalCharge(built) == 0 and all(atom.GetFormalCharge() == 0 for atom in built.GetAtoms()),
               "invalid_product: charged")
        _check(not any(atom.GetNumRadicalElectrons() for atom in built.GetAtoms()), "product_radical")
        actual = atom_counts(built)
        _check(actual == expected,
               f"element_balance_failed: expected {dict(expected)}, observed {dict(actual)}")
        Chem.AssignStereochemistry(built, cleanIt=True, force=True)
        key = canonical(built)
        built_maps = {atom.GetAtomMapNum() for atom in built.GetAtoms()}
        path = {
            "a_site": ai, "b_site": bi, "template_id": template["template_id"],
            "deleted_atom_maps": deleted_maps,
            "added_atom_maps": dict(edits.added_maps),
            "coupled_atom_maps": {f"a.{name}": index + 1 for name, index in sites_a[ai].items()}
                                   | {f"b.{name}": index + offset + 1 for name, index in sites_b[bi].items()},
            "mapped_product_smiles": Chem.MolToSmiles(built),
        }
        coupled_sites = {"a": sites_a[ai], "b": sites_b[bi]}
        unused_sites = {"a": sites_a[other_a], "b": sites_b[other_b]}
        for field, selector in template["trace"].items():
            map_number = _trace_map(selector, coupled_sites, unused_sites, offset, edits.added_maps)
            _check(map_number in built_maps, f"trace field {field!r} references a deleted atom")
            path[field] = map_number
        if key in unique:
            unique[key]["attachment_maps"].append(path)
        else:
            unique[key] = {
                "id": "M-" + digest({"smiles": key, "model": template["model_id"]})[:20],
                "product_smiles": key,
                "formula": rdMolDescriptors.CalcMolFormula(built),
                "attachment_maps": [path],
                "model": template["model_id"],
                "template_id": template["template_id"],
                "feasibility_status": "virtual_unverified",
                "unspecified_stereo": len([item for item in Chem.FindPotentialStereo(built)
                                           if str(item.specified) == "Unspecified"]),
            }
    rows = sorted(unique.values(), key=lambda row: row["id"])
    return rows[:max_products], len(rows) > max_products


def infer_template(components, templates):
    """Select a unique template from registry entries by role labels and explicit SMILES."""
    matches = []
    for identifier, entry in templates.items():
        definition = entry["definition"]
        if (definition["roles"]["a"]["label"] == components["a"]["role"]
                and definition["roles"]["b"]["label"] == components["b"]["role"]):
            matches.append((identifier, definition))
    if not matches:
        pairs = sorted({(entry["definition"]["roles"]["a"]["label"], entry["definition"]["roles"]["b"]["label"])
                        for entry in templates.values()})
        raise TemplateError(f"No template matches monomer roles ({components['a']['role']}, {components['b']['role']}); "
                            f"known role pairs: {pairs}. Specify reaction_template or provide template_files.")
    if len(matches) > 1:
        refined = []
        for identifier, definition in matches:
            compatible = True
            for side in ("a", "b"):
                inp = components[side]["input"]
                entries = inp.get("items", []) if inp.get("mode") == "list" else [inp]
                for entry in entries:
                    if entry.get("mode") == "smiles":
                        try:
                            validate_monomer(entry["value"], components[side]["role"], definition)
                        except ValueError:
                            compatible = False
                            break
                if not compatible:
                    break
            if compatible:
                refined.append((identifier, definition))
        if len(refined) == 1:
            matches = refined
        elif len(refined) > 1:
            raise TemplateError(f"Ambiguous reaction templates: {sorted(item[0] for item in refined)}; "
                                "specify reaction_template or provide template_files.")
        else:
            raise TemplateError("Explicit monomer SMILES do not match any template with roles "
                                f"({components['a']['role']}, {components['b']['role']}): "
                                f"{sorted(item[0] for item in matches)}.")
    return matches[0][1]


def validate_template_file(path):
    entry = load_template_file(path)
    template = entry["definition"]
    report = {"valid": True, "template_id": template["template_id"], "model_id": template["model_id"],
              "roles": {side: template["roles"][side]["label"] for side in ("a", "b")},
              "examples": [], "errors": []}
    for index, example in enumerate(template["validation_examples"]):
        try:
            products, truncated = construct(example["a"], example["b"], template)
            formulas = [row["formula"] for row in products]
            passed = bool(products) and all(formula == example["expected_formula"] for formula in formulas)
            report["examples"].append({"index": index, "product_count": len(products), "truncated": truncated,
                                       "formulas": formulas, "expected_formula": example["expected_formula"],
                                       "passed": passed})
            if not passed:
                report["valid"] = False
                report["errors"].append(f"validation_examples[{index}]: expected {example['expected_formula']}, observed {formulas}")
        except Exception as error:
            report["valid"] = False
            report["examples"].append({"index": index, "passed": False, "error": str(error)})
            report["errors"].append(f"validation_examples[{index}]: {error}")
    return report
