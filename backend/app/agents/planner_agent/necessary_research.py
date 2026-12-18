"""Bounded public research for structured planning requirements."""
from dataclasses import dataclass
import re

from .contracts import VerificationLevel, route_evidence_applies
from .effective_facts import resolve_effective_activity_facts


@dataclass(frozen=True)
class ResearchGap:
    kind: str
    subject: str
    day: str
    destination: str = ""

    @property
    def priority(self):
        return {"opening_hours": 0, "route": 1, "price": 2}[self.kind]

    @property
    def reason(self):
        return {"opening_hours": "required_hours_missing", "route": "adjacent_route_missing",
                "price": "required_price_missing"}[self.kind]


def identify(workspace):
    w = workspace
    if not w.brief:
        return ()
    places = {p: v for p, v in w.evidence_by_place_id.items()
              if w.evidence_store.is_place_eligible(p) and v.provenance.verified
              and w.candidate_decisions.get(p) != "discarded"}
    gaps = []
    draft = w.draft_itinerary
    scheduled = {(d.day_date, a.place_id) for d in (draft.days if draft else ()) for a in d.activities}
    for req in w.completion_requirements or ():
        if req.kind not in {"activity", "fact"}:
            continue
        for pid, p in places.items():
            if req.subject.casefold().strip() not in {p.name.casefold(), pid.casefold(), (p.local_name or "").casefold()}:
                continue
            days = [day for day, q in scheduled if q == pid]
            if req.kind == "fact" or (not days and len(w.brief.planned_dates) == 1):
                days = list(w.brief.planned_dates)
            kinds = ([req.fact_type] if req.kind == "fact" else ["opening_hours"])
            if req.kind == "activity" and any(c.kind == "budget_ceiling" for c in w.brief.hard_constraints):
                kinds.append("price")
            for day in days:
                eff = resolve_effective_activity_facts(place=p, day_date=day, trip_currency=w.brief.currency,
                    participant_count=w.brief.participant_count, evidence_store=w.evidence_store)
                for kind in kinds:
                    missing = (not eff.opening_hours_verified if kind == "opening_hours" else
                               not eff.cost.reliable_upper_bound if kind == "price" else False)
                    # Explicit fact requirements need a completion-eligible fact.
                    if req.kind == "fact" and kind in {"opening_hours", "price"}:
                        missing = not any(f.subject_place_id == pid and f.fact_type == kind
                            and f.verification_level is VerificationLevel.CONSTRAINT_ELIGIBLE
                            and f.status.value == "supported" and f.applicable_date in (None, day.isoformat())
                            for f in w.evidence_store.facts_by_id.values())
                    if missing:
                        gaps.append(ResearchGap(kind, pid, day.isoformat()))
    gaps.extend(route_gaps(w, draft))
    order = {"opening_hours": 0, "route": 1, "price": 2}
    return tuple(sorted(set(gaps), key=lambda g: (order[g.kind], g.day, g.subject, g.destination)))


def route_gaps(w, draft):
    places = {p for p, v in w.evidence_by_place_id.items()
              if w.evidence_store.is_place_eligible(p) and v.provenance.verified
              and w.candidate_decisions.get(p) != "discarded"}
    gaps = []
    for d in (draft.days if draft else ()):
        acts = sorted(d.activities, key=lambda a: a.start_hour)
        for a, b in zip(acts, acts[1:]):
            if a.place_id not in places or b.place_id not in places:
                continue
            departure = a.start_hour + (a.duration_min or 0) / 60
            if not any(r.origin_place_id == a.place_id and r.destination_place_id == b.place_id
                       and route_evidence_applies(r, day_date=d.day_date, departure_hour=departure)
                       for r in w.route_evidence_by_id.values()):
                gaps.append(ResearchGap("route", a.place_id, d.day_date.isoformat(), b.place_id))
    return tuple(gaps)


def extract_claim(kind, page, name, day, currency, locality):
    """Accept only explicit, single-line public claims. Other text needs review."""
    if not locality or locality.casefold() not in page.content_excerpt.casefold():
        return None
    for line in page.content_excerpt.splitlines():
        if name.casefold() not in line.casefold() or len(line) > 500:
            continue
        if kind == "opening_hours":
            m = re.search(r"\b(daily|every day|" + re.escape(day) +
                          r")\s+(\d{2}:\d{2})\s*[-–]\s*(\d{2}:\d{2})\b", line, re.I)
            if m:
                return dict(value=f"{m[2]}-{m[3]}", supporting_excerpt=line,
                    applicable_date=day if m[1] == day else None, applicable_days="daily" if m[1] != day else None)
        if kind == "price":
            m = re.search(r"\badult\s+admission\s+(" + re.escape(currency) +
                          r")\s+(\d+(?:\.\d{1,2})?)\s+per person\b", line, re.I)
            if m:
                return dict(value=float(m[2]), currency=currency, unit="per_person", audience="adult",
                            supporting_excerpt=line)
    return None
