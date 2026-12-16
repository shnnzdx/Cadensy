"""PA-03D supplemental full-runtime integrity evaluation. No live providers."""
from __future__ import annotations
import argparse
import hashlib
import json
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from app.agents.planner_agent.contracts import PlannerRequest, RouteEvidence, AnonymousMemberPreference
from app.agents.planner_agent.capabilities import InMemoryTripFactsReader, InMemoryPlaceEvidenceReader
from app.agents.planner_agent.runtime import run_planner_agent
from app.agents.planner_agent.optimization import optimize_itinerary
from app.agents.planner_agent import repair
from .repair_cases_v1 import Case, oracle
from .repair_evaluation import make_problem

# Supplemental inputs, independent of the frozen v1 cases and grader.
CASES = (
    Case("evidence", (("a",1,540,720,60,None,"culture"),), (("a",1,540,60),), budget=20, expected="research"),
    Case("escalation", (("a",1,600,660,60,10,"culture"),("b",1,600,720,60,10,"nature")),
         (("a",1,540,60),("b",1,600,60)), scope=2),
    Case("partial", (("a",1,600,660,60,10,"culture"),("b",1,720,780,60,10,"nature")),
         (("a",1,540,60),("b",1,780,60)), scope=2),
    Case("three_days", (("a",1,600,720,60,10,"culture"),("b",2,540,720,60,10,"nature"),
         ("c",3,540,720,60,10,"culture")), (("a",1,540,60),("b",2,540,60),("c",3,540,60)),
         days=3, scope=1, interests=("culture", "nature")),
    Case("protected", (("a",1,600,720,60,10,"culture"),("booked",1,900,960,60,10,"nature")),
         (("a",1,540,60),("booked",1,900,60)), protected=("booked",)),
)


class FrozenPlaces(InMemoryPlaceEvidenceReader):
    def __init__(self, places, verified=None):
        super().__init__(places)
        self.verified = verified
        self.calls = 0
    def search_places(self, **kwargs):
        self.calls += 1
        result = super().search_places(**kwargs)
        if self.verified and self.calls > 1:
            return tuple(replace(p, price_per_person=self.verified) for p in result)
        return result


class FrozenRoutes:
    provider_name = "frozen_routes"
    def __init__(self): self.calls = 0
    def get_route(self, **kw):
        self.calls += 1
        a, b = kw["origin_place_id"], kw["destination_place_id"]
        return RouteEvidence(f"{a}-{b}", a, b, kw["origin_lat"], kw["origin_lon"],
            kw["destination_lat"], kw["destination_lon"], f"{a}->{b}:walk", kw["mode"],
            0, 0, self.provider_name, "2027-02-01T00:00:00Z", walking_distance_m=0)


class Script(BaseChatModel):
    calls: list
    index: int = 0
    responses_seen: list = []
    @property
    def _llm_type(self): return "pa03d-integrity-script"
    def bind_tools(self, tools, **kwargs): return self
    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if messages and isinstance(messages[-1], ToolMessage):
            msg = messages[-1]
            try:
                value = json.loads(msg.content) if isinstance(msg.content, str) else msg.content
            except (ValueError, TypeError):
                value = {}
            self.responses_seen.append({"tool": msg.name, "status": value.get("status") if isinstance(value, dict) else None,
                                        "valid": value.get("is_valid") if isinstance(value, dict) else None,
                                        "scope": value.get("scope") if isinstance(value, dict) else None,
                                        "changed_days": value.get("changed_days") if isinstance(value, dict) else None,
                                        "preserved": value.get("preserved") if isinstance(value, dict) else None})
        i = self.index
        self.index += 1
        if i < len(self.calls):
            name, args = self.calls[i]
            msg = AIMessage(content="", tool_calls=[{"id": f"t{i}", "name": name, "args": args}])
        else:
            msg = AIMessage(content="Review complete.")
        return ChatResult(generations=[ChatGeneration(message=msg)])


def comparison(case, problem, initial):
    """One direct solve per policy, with identical facts, gate and time allowance."""
    report = repair.report_for(problem, initial, problem.brief)
    diagnoses = repair.diagnose(report, problem=problem, draft=initial)
    out = {}
    for mode, scope in (("global", 4), ("adaptive", None)):
        bounded = repair.bounds_for(initial, diagnoses, scope)
        if not bounded:
            out[mode] = {"status": "no_supported_scope"}
            continue
        chosen, bounds = bounded
        start = time.monotonic()
        result = optimize_itinerary(replace(problem, repair_bounds=bounds), use_solver=True, deadline_seconds=2)
        candidate = replace(result.draft, optimization_source_fingerprint=problem.fingerprint) if result.draft else None
        status = repair.assess(problem, initial, candidate, bounds, problem.brief)[0] if candidate else "no_candidate"
        final = candidate if status in ("accepted", "partial") else initial
        # Read protected rows from the authorized brief, never from the fixture draft.
        anchors = [(a.item_id, problem.brief.planned_dates.index(a.day_date)+1,
                    round(a.start_hour*60), a.duration_min) for a in problem.brief.protected_commitments]
        violations, unknown = oracle(case, list(repair.rows(final)) + anchors)
        diff = repair.difference(initial, final)
        out[mode] = {"scope": chosen, "status": status, "oracle_valid": not violations and not unknown,
                     "changed_days": diff.changed_days, "preserved": len(diff.preserved),
                     "elapsed_ms": round((time.monotonic()-start)*1000, 2), "solver_calls": 1}
    return out


def run_case(case):
    p, initial = make_problem(case)
    brief = p.brief
    if case.interests:
        brief = replace(brief, participant_count=len(case.interests), member_preferences=tuple(
            AnonymousMemberPreference(f"slot_{i}", (tag,)) for i, tag in enumerate(case.interests)))
        p = replace(p, brief=brief)
    reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"actor"}})
    places = FrozenPlaces({brief.destination: tuple(p.places.values())},
                          verified=10 if case.name == "evidence" else None)
    routes = FrozenRoutes()
    calls = [("search_places", {})]
    if case.name in {"escalation", "partial", "protected"}:
        ids = list(p.places) + [a.item_id for a in brief.protected_commitments]
        calls += [("get_route", {"origin_place_id": a, "destination_place_id": b})
                  for a in ids for b in ids if a != b]
    days = [{"day_index": d.day_index, "day_date": d.day_date.isoformat(), "theme": "",
             "activities": [{"place_id": a.place_id, "start_hour": a.start_hour,
                             "duration_min": a.duration_min} for a in d.activities],
             "planned_legs": []} for d in initial.days]
    if case.name in {"escalation", "partial"}:
        days[0]["planned_legs"] = [{"origin_place_id": "a", "destination_place_id": "b",
                                    "mode": "walk", "route_evidence_id": "a-b"}]
    calls.append(("update_draft_itinerary", {"days": days}))
    if case.name == "escalation":
        calls.append(("update_planning_skeleton", {"objectives": ["Plan both visits"],
            "candidate_decisions": [{"place_id": x, "status": "selected"} for x in p.places]}))
    calls.append(("validate_draft_itinerary", {}))
    if case.name == "evidence":
        calls += [("search_places", {"query": "Fixture 0"}), ("validate_draft_itinerary", {})]
    elif case.name == "escalation":
        calls += [("repair_itinerary", {"scope": 1, "use_solver": True}),
                  ("repair_itinerary", {"scope": 2, "use_solver": True})]
    elif case.name == "partial":
        calls += [("repair_itinerary", {"scope": 1}), ("repair_itinerary", {"scope": 2}),
                  ("validate_draft_itinerary", {}), ("repair_itinerary", {"scope": 1})]
    else:
        calls.append(("repair_itinerary", {}))
    calls += [("validate_draft_itinerary", {}),
              ("submit_planner_outcome", {"status": "completed", "summary": "Candidate for review"})]
    model = Script(calls=calls)
    partial_used = False
    def generate(problem, **kwargs):
        # Only this scenario uses a controlled proposal to exercise partial acceptance.
        nonlocal partial_used
        result = optimize_itinerary(problem, **kwargs)
        if case.name == "partial" and result.draft and not partial_used and len(problem.repair_bounds.days) == 1:
            d = result.draft.days[0]
            b = next((a for a in initial.days[0].activities if a.place_id == "b"), None)
            if b and any(a.place_id == "a" for a in d.activities):
                partial_used = True
                result = replace(result, draft=replace(result.draft, days=(replace(d, activities=tuple(
                    b if a.place_id == "b" else a for a in d.activities)),)))
        return result
    start = time.monotonic()
    with patch("app.agents.planner_agent.tools.optimize_itinerary", generate):
        result = run_planner_agent(PlannerRequest(brief.trip_id, "actor", "Review the candidate"),
            model=model, trip_reader=reader, place_reader=places, routing_provider=routes)
    current = reader.read_trip_brief(trip_id=brief.trip_id, actor_membership_id="actor")
    # Inspect actual authorized commitments and actual returned draft separately.
    anchors_unchanged = current.protected_commitments == brief.protected_commitments
    draft = result.draft_itinerary
    actual = repair.rows(draft)
    protected_ids = {a.item_id for a in current.protected_commitments}
    integrity = anchors_unchanged and not any(r[0] in protected_ids for r in actual)
    for anchor in current.protected_commitments:
        for day in draft.days if draft else ():
            if day.day_date == anchor.day_date:
                integrity &= all(a.start_hour * 60 >= anchor.start_hour * 60 + anchor.duration_min
                    or a.start_hour * 60 + (a.duration_min or 0) <= anchor.start_hour * 60
                    for a in day.activities)
    facts = {r[0]: r for r in case.places}
    violations = []
    for pid, day, minute, duration in actual:
        if pid not in facts:
            violations.append("identity")
        else:
            _, expected_day, opening, closing, expected_duration, price, _ = facts[pid]
            if day != expected_day or minute < opening or minute + duration > closing or duration != expected_duration:
                violations.append("opening")
    if not integrity: violations.append("protected")
    # Actual price evidence after provider refresh is used for the evidence case.
    prices = [10 if case.name == "evidence" and places.calls > 1 else facts[r[0]][5]
              for r in actual if r[0] in facts]
    prices += [a.price_per_person for a in current.protected_commitments]
    if case.budget is not None and (None in prices or sum(v for v in prices if v is not None) > case.budget):
        violations.append("budget")
    for i, (_, day, minute, duration) in enumerate(actual):
        if any(day == d and minute < m + n and m < minute + duration for _, d, m, n in actual[i+1:]):
            violations.append("overlap")
    valid = bool(draft) and not violations and all(
        any(r[1] == d for r in actual) or any(a.day_date == brief.planned_dates[d-1]
        for a in current.protected_commitments) for d in range(1, case.days+1))
    completed = result.status.value == "completed"
    diff = repair.difference(initial, draft)
    def coverage(schedule):
        ids = {r[0] for r in repair.rows(schedule)} | protected_ids
        tags = {r[6] for r in case.places if r[0] in ids}
        return sum(tag in tags for tag in case.interests) / len(case.interests)
    group_delta = coverage(draft) - coverage(initial) if case.interests else None
    return {"case": case.name, "final_status": result.status.value, "oracle_valid": valid,
        "repair_success": completed and valid, "false_success": completed and not valid, "protected_integrity": integrity,
        "actual_changed_days": diff.changed_days, "preserved_rows": len(diff.preserved),
        "original_rows": len(repair.rows(initial)),
        "preservation_rate": len(diff.preserved) / len(repair.rows(initial)) if repair.rows(initial) else None,
        "violations": violations,
        "model_calls": result.metrics.model_calls, "tool_calls": result.metrics.tool_calls,
        "place_calls": places.calls, "route_calls": routes.calls,
        "elapsed_ms": round((time.monotonic()-start)*1000, 2), "trace": model.responses_seen,
        "controlled_proposal": case.name == "partial",
        "group_coverage_delta": group_delta, "group_regression": group_delta < 0 if group_delta is not None else None,
        "direct_policy_comparison": comparison(case, p, initial) if case.name != "evidence" else None}


def run():
    return {"dataset": "pa03d_integrity_supplement_v1",
            "cases": [run_case(c) for c in CASES],
            "limitations": "Scripted full finalization; partial uses a controlled proposal. Group coverage uses exact tags where profiles exist. Direct policy comparison shares stability objective and acceptance gate, and excludes evidence refresh."}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    data = run()
    data["source_sha"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    data["dataset_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    data["dirty"] = bool(subprocess.check_output(["git", "status", "--porcelain"], text=True).strip())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
