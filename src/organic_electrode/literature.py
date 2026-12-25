"""Extract page-addressable text and method evidence; never guess missing settings."""
import re
from pathlib import Path

from .common import digest, need, save_json, write_text

_LEFT = r"(?<![A-Za-z0-9])"
_RIGHT = r"(?![A-Za-z0-9])"
PATTERNS = {
    "quantum.method": _LEFT + r"(?:ω?B97X-?D|wB97XD|CAM-?B3LYP|M06-?2X|M06|PBE0|B3LYP-?D3|B3LYP|B3PW91|HSE06|TPSS|PBE)" + _RIGHT,
    "quantum.basis": _LEFT + r"(?:def2[- ]?(?:TZVPP|TZVP|SVP)|6-31(?:1)?\+?\+?G\((?:d(?:,p)?|p)\)|6-31G|cc-pV(?:D|T|Q)Z)" + _RIGHT,
    "quantum.solvation.model": _LEFT + r"(?:SMD|IEFPCM|PCM|CPCM)" + _RIGHT,
    "quantum.solvation.solvent": _LEFT + r"(?:water|acetonitrile|tetrahydrofuran|THF|N,N-dimethylformamide|DMF|dichloromethane|DCM|chloroform|toluene|dimethyl sulfoxide|DMSO|ethanol|methanol|acetone|chlorobenzene|1,4-dioxane)" + _RIGHT,
    "quantum.dispersion": _LEFT + r"(?:EmpiricalDispersion\s*=\s*GD3BJ|GD3BJ|D3\(BJ\)|GD3|D3 correction|Grimme)" + _RIGHT,
    "quantum.optimization": _LEFT + r"(?:geometry optimi[sz]ation|opt\s*\+\s*freq|optimization of the geometry|Opt(?==|(?![A-Za-z0-9])))" + _RIGHT,
    "quantum.frequency": _LEFT + r"(?:frequency (?:calculation|analysis|computation)s?|vibrational frequenc(?:y|ies)|no imaginary frequenc(?:y|ies)|opt\s*\+\s*freq|freq(?![A-Za-z0-9]))" + _RIGHT,
    "quantum.charge": _LEFT + r"(?:charge\s*(?:of|=|:)?\s*-?\d+|neutral(?: molecule)?|closed[- ]shell)" + _RIGHT,
    "quantum.multiplicity": _LEFT + r"(?:multiplicity\s*(?:of|=|:)?\s*\d+|singlet(?: state)?|doublet|triplet)" + _RIGHT,
    "model.template_hint": _LEFT + r"(?:N-?H[- ]?capp?ed|C-?H[- ]?capp?ed|hydrogen[- ]?capp?ed|terminal (?:amino|amine|anhydride|carboxyl|hydroxyl)|(?:COOH|NH2|OH|NCO)[- ]?terminated|imide[- ]?terminated|end[- ]?capped|finite (?:molecular )?model|repeat unit|oligomer|monomer|dimer|trimer)" + _RIGHT,
    "reaction.type": _LEFT + r"(?:imidization|imidation|polyimide|polyamide|polyester|polyurethane|Schiff[- ]base|imine|amide|ester|urethane|carbamate)" + _RIGHT,
    "software.version": _LEFT + r"Gaussian\s*(?:16|09|03|G16|G09)" + _RIGHT,
}
UNRESOLVED_FIELDS = (
    "model.template", "model.connection", "model.capping",
    "quantum.charge", "quantum.multiplicity", "quantum.solvation.solvent",
    "quantum.optimization_max_cycles", "quantum.frequency",
)


def read_references(task_path, task, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    evidence, sources = [], []
    seen = set()
    for reference in task.get("references", []):
        identity = reference["id"]
        need(identity not in seen, "Duplicate reference ID")
        seen.add(identity)
        if reference["kind"] != "file":
            sources.append({**reference, "status": "full_text_required"})
            continue
        path = (Path(task_path).resolve().parent / reference["path"]).resolve()
        need(path.is_file(), f"Reference missing: {path}")
        if path.suffix.lower() == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(path)
            need(not reader.is_encrypted, "Encrypted PDF: supply an accessible copy")
            pages = [page.extract_text() or "" for page in reader.pages]
        else:
            need(path.suffix.lower() in {".txt", ".md"}, "Supply PDF, TXT or Markdown references")
            pages = [path.read_text(encoding="utf-8-sig")]
        sid = digest(path.read_bytes())
        sources.append({"id": identity, "filename": path.name, "sha256": sid,
                        "pages": len(pages), "status": "text_extracted" if any(p.strip() for p in pages) else "ocr_or_visual_reading_required"})
        found_fields = set()
        for page_number, text in enumerate(pages, 1):
            write_text(output / f"{sid[:16]}-page-{page_number:04}.txt", text)
            for field, pattern in PATTERNS.items():
                for match in re.finditer(pattern, text, re.I):
                    found_fields.add(field)
                    figure = re.search(r"\b(?:Figure|Fig\.?|Scheme|Table)\s*S?\d+[A-Za-z]?",
                                       text[max(0, match.start()-200):match.end()+200], re.I)
                    evidence.append({"field": field, "value": match.group(), "status": "requires_context_review",
                                     "source_id": identity, "pdf_page": page_number,
                                     "locator": {"pdf_page": page_number, "printed_page": None,
                                                 "figure": figure.group() if figure else None},
                                     "evidence_excerpt": text[max(0, match.start()-120):match.end()+120],
                                     "extraction_method": "text_pattern", "applicability": "unresolved"})
        for field in UNRESOLVED_FIELDS:
            if field not in found_fields:
                evidence.append({"field": field, "value": None, "status": "not_detected_in_extracted_text",
                                 "absence_verified": False,
                                 "source_id": identity, "pdf_page": None, "locator": {"pdf_page": None}})
    values = {}
    for item in evidence:
        if item["value"] is not None:
            values.setdefault(item["field"], set()).add(item["value"].casefold())
    conflicts = [field for field, items in values.items() if len(items) > 1]
    report = {"sources": sources, "evidence": evidence,
              "candidate_values": {field: sorted(items) for field, items in sorted(values.items())},
              "potential_conflicts": conflicts,
              "automatic_protocol_resolution": False,
              "not_detected_is_not_proof_of_absence": True,
              "next_step": "Agent reads page text and figures, reviews context and fills explicit task fields with citations."}
    save_json(output / "method-evidence.json", report)
    return report
