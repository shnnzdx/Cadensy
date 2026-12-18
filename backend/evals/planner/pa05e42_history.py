"""Read the three existing V2 records after verifying their published hashes."""
import hashlib
import json
from pathlib import Path

from . import pa05e4_semantic_planning as sp

REPORTS = Path(__file__).resolve().parents[1] / "reports"
EVIDENCE = REPORTS / "pa05e41_semantic_probe_evidence_v2/summary.json"

# Engineering interpretation of the explicit, reviewed missing_information fields.
CATEGORIES = {
    ("1", "fixture:place-1"): ("general lack of visit duration",),
    ("1", "fixture:place-2"): ("general lack of visit duration",),
    ("2", "fixture:place-1"): ("visit duration", "interests and museum size"),
    ("2", "fixture:place-2"): ("visit duration", "exhibits or tours"),
    ("3", "fixture:place-1"): ("expected duration or reliable estimate",),
    ("3", "fixture:place-2"): ("expected duration or reliable estimate",),
}


def project(source):
    evidence = json.loads(EVIDENCE.read_text(encoding="utf8"))
    for name, expected in evidence["source_sha256"].items():
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != expected:
            raise RuntimeError("historical_source_hash_mismatch")
    guard = sp.ProtectedDataRegistry()
    data = sp.frozen_input()
    names = {p.id: p.name for p in data.required_places}
    rows = []
    for attempt in range(1, 4):
        record = json.loads((source / f"result-{attempt}.json").read_text(encoding="utf8"))
        for a in record["proposal"]["activity_intents"]:
            d = a["duration"]
            row = {"attempt": attempt, "place_id": a["place_id"], "place": names[a["place_id"]],
                "disposition": a["disposition"], "proposed_date": a["proposed_date"], "purpose": a["purpose"],
                "priority": a["priority"], "duration": {k: d[k] for k in
                    ("disposition", "minutes", "source", "uncertainty", "missing_information")},
                "reason": a["reason"], "unresolved_needs": a["unresolved_needs"],
                "explanation_categories": CATEGORIES[(str(attempt), a["place_id"])],
                "category_basis": "engineering interpretation of explicit missing_information"}
            sp.check_semantic_text(guard, json.dumps(row, ensure_ascii=False), data.dates)
            rows.append(row)
    if len(rows) != 6:
        raise RuntimeError("unexpected_historical_count")
    return {"source": "PA-05E.4.1 V2 existing local records", "rows": rows,
        "finding": "All six lack a visit duration or estimate; none explicitly requires an official duration.",
        "limitation": "Explicit output explanations only; no hidden reasoning or causal attribution.",
        "source_sha256": evidence["source_sha256"]}
