"""Controlled PA-03D comparison. No external model, provider or database."""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
import subprocess
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agents.planner_agent.contracts import (
    AnonymousMemberPreference, DraftActivity, DraftDay, DraftItinerary, HardConstraintSpec,
    PlannerBudget, ProtectedCommitment,
)
from app.agents.planner_agent.optimization import optimize_itinerary
from app.agents.planner_agent import repair
from app.agents.planner_agent.effective_facts import reproject_draft_with_effective_facts
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools
from app.agents.planner_agent.runtime import create_planner_agent
from app.agents.planner_agent.capabilities import InMemoryTripFactsReader, InMemoryPlaceEvidenceReader
from .group_evaluation import DAY, fixture
from .repair_cases_v1 import CASES, oracle


def make_problem(case):
    tags = tuple(p[6] for p in case.places)
    prices = tuple(p[5] for p in case.places)
    hard = (HardConstraintSpec("budget", "budget_ceiling", {"max_total_per_person": case.budget},
                               "Required budget"),) if case.budget is not None else ()
    members = tuple(AnonymousMemberPreference(f"slot_{i}", (tag,)) for i, tag in enumerate(case.interests))
    p = fixture(case.name, members, days=case.days, tags=tags, prices=prices, hard=hard)
    old_ids = list(p.places)
    places = {}
    for old, (pid, day, opening, closing, duration, price, tag) in zip(old_ids, case.places):
        if pid in case.protected:
            continue
        weekday = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")[(DAY + timedelta(days=day-1)).weekday()]
        hh = lambda m: f"{m//60:02}:{m%60:02}"
        places[pid] = replace(p.places[old], place_id=pid, duration_min=duration,
                              opening_hours_text=f"{weekday} {hh(opening)}-{hh(closing)}",
                              opens_hour=opening/60, closes_hour=closing/60)
    anchors = []
    for pid, day, start, duration in case.draft:
        if pid in case.protected:
            anchors.append(ProtectedCommitment(pid, DAY+timedelta(days=day-1), start/60,
                duration, pid, pid, "booked", price_per_person=next(x[5] for x in case.places if x[0]==pid),
                price_source="verified", currency="USD", latitude=40, longitude=-80))
    brief = replace(p.brief, protected_commitments=tuple(anchors))
    routes = {}
    mapping = dict(zip(old_ids, (x[0] for x in case.places)))
    for r in p.routes.values():
        a, b = mapping[r.origin_place_id], mapping[r.destination_place_id]
        rr = replace(r, route_evidence_id=f"{a}-{b}", origin_place_id=a, destination_place_id=b,
                     direction_key=f"{a}->{b}:walk")
        routes[rr.route_evidence_id] = rr
    days = tuple(DraftDay(i, DAY+timedelta(days=i-1), "", tuple(
        DraftActivity(pid, places[pid].name, start/60, dur) for pid, d, start, dur in case.draft
        if d == i and pid not in case.protected)) for i in range(1, case.days+1))
    problem = replace(p, brief=brief, places=places, routes=routes)
    draft = DraftItinerary(brief.destination, brief.currency, days, None, True,
                           optimization_required_validation=True)
    return problem, reproject_draft_with_effective_facts(draft=draft, brief=brief, verified_places=places)


class RepairScript(BaseChatModel):
    """Deterministic tool calls. This does not measure autonomous model decisions."""
    calls: int = 0
    @property
    def _llm_type(self):
        return "pa03d-script"
    def bind_tools(self, tools, **kwargs):
        return self
    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        script = [("validate_draft_itinerary", {}), ("repair_itinerary", {"use_solver": True}),
                  ("validate_draft_itinerary", {}),
                  ("submit_planner_outcome", {"status": "incomplete", "summary": "Review result"})]
        if self.calls == 3:
            for message in reversed(messages):
                if isinstance(message, ToolMessage) and message.name == "validate_draft_itinerary":
                    try:
                        if isinstance(message.content, str):
                            try:
                                report = json.loads(message.content)
                            except json.JSONDecodeError:
                                report = ast.literal_eval(message.content)
                        else:
                            report = message.content
                        if report.get("is_valid"):
                            script[3][1]["status"] = "completed"
                    except (ValueError, SyntaxError, AttributeError):
                        pass
                    break
        i = self.calls
        self.calls += 1
        msg = (AIMessage(content="", tool_calls=[{"id": f"call{i}", "name": script[i][0],
                "args": script[i][1]}]) if i < len(script) else AIMessage(content="Review complete."))
        return ChatResult(generations=[ChatGeneration(message=msg)])


def scripted_runtime(p, initial):
    reader = InMemoryTripFactsReader({p.brief.trip_id: p.brief}, {p.brief.trip_id: {"actor"}})
    places = InMemoryPlaceEvidenceReader({p.brief.destination: tuple(p.places.values())})
    ws = PlanningWorkspace("repair-eval", p.brief.trip_id, "actor", brief=p.brief,
        evidence_by_place_id=dict(p.places), route_evidence_by_id=dict(p.routes), draft_itinerary=initial)
    model = RepairScript()
    agent, _ = create_planner_agent(model=model, workspace=ws, trip_reader=reader, place_reader=places,
                                    budget=PlannerBudget(), goal="Review the candidate")
    agent.invoke({"messages": [HumanMessage(content="Review the candidate")]}, config={"recursion_limit": 120})
    return ws, model.calls


def oracle_rows(case, draft):
    rows = list(repair.rows(draft))
    if draft:
        rows.extend(r for r in case.draft if r[0] in case.protected)
    return tuple(rows)


def measure(case, p, before, after, status, started, calls, scope):
    rows = oracle_rows(case, after) if after else ()
    violations, unknown = oracle(case, rows)
    valid = bool(after) and not violations and not unknown and all(
        any(r[1] == day for r in rows) for day in range(1, case.days+1))
    diff = repair.difference(before, after)
    old = set(repair.rows(before)); new = set(repair.rows(after))
    def coverage(schedule):
        tags = {x[6] for x in case.places if x[0] in {r[0] for r in oracle_rows(case, schedule)}} if schedule else set()
        return int(100 * sum(t in tags for t in case.interests) / len(case.interests)) if case.interests else None
    old_cov, new_cov = coverage(before), coverage(after)
    return dict(status=status, oracle_valid=valid, violations=sorted(violations), unknown=sorted(unknown),
        requested_scope=scope, changed_days=list(diff.changed_days),
        preserved_rows=len(old & new), original_rows=len(old),
        protected_integrity=not any(v == "protected" for v in violations),
        group_coverage_before=old_cov, group_coverage_after=new_cov,
        group_regression=(old_cov is not None and new_cov is not None and new_cov < old_cov),
        false_success=status == "accepted" and not valid,
        model_calls=0, tool_calls=calls, provider_calls=0,
        elapsed_ms=round((time.monotonic()-started)*1000, 2))


def run():
    results = []
    for case in CASES:
        p, initial = make_problem(case)
        if not case.draft:
            initial = None
        modes = {}
        for mode in ("disabled", "global", "adaptive"):
            started = time.monotonic(); after = initial; status = "preserved"; scope = None; calls = 0
            if initial is None:
                status = "planning"
            elif mode != "disabled":
                report = repair.report_for(p, initial, p.brief)
                diagnosis = repair.diagnose(report, problem=p, draft=initial)
                bounded = repair.bounds_for(initial, diagnosis)
                if not report.is_valid and bounded:
                    scope, bounds = bounded
                    if mode == "global":
                        scope = 4
                        _, bounds = repair.bounds_for(initial, diagnosis, 4)
                    calls = 1
                    result = optimize_itinerary(replace(p, repair_bounds=bounds), use_solver=True,
                                                deadline_seconds=2)
                    if result.draft:
                        candidate = replace(result.draft, optimization_source_fingerprint=p.fingerprint)
                        status, _, _, _, _ = repair.assess(p, initial, candidate, bounds, p.brief)
                        if status in ("accepted", "partial"):
                            after = candidate
                    else:
                        status = "no_candidate"
                elif not report.is_valid:
                    status = "research_or_clarify"
            modes[mode] = measure(case, p, initial, after, status, started, 0, scope)
            modes[mode]["solver_calls"] = calls
        started = time.monotonic()
        ws, model_calls = scripted_runtime(p, initial)
        history = ws.repair_history
        status = history[-1]["status"] if history else ("planning" if initial is None else "preserved_or_research")
        runtime = measure(case, p, initial, ws.draft_itinerary, status, started,
                          len(ws.tool_call_names), history[-1]["scope"] if history else None)
        runtime["model_calls"] = model_calls
        runtime["solver_attempts"] = len(history)
        runtime["tool_trace"] = list(ws.tool_call_names)
        runtime["proposed_outcome"] = ws.proposed_outcome.status.value if ws.proposed_outcome else None
        runtime["false_completion"] = runtime["proposed_outcome"] == "completed" and not runtime["oracle_valid"]
        runtime["scope_escalations"] = max(0, len(history) - 1)
        runtime["no_op_preserved"] = repair.rows(initial) == repair.rows(ws.draft_itinerary)
        results.append(dict(case=case.name, expected=case.expected, modes=modes, scripted_runtime=runtime))
    summary = {}
    for mode in ("disabled", "global", "adaptive"):
        repairable = [r for r in results if r["expected"] == "repair"]
        summary[mode] = dict(repair_success=sum(r["modes"][mode]["oracle_valid"] for r in repairable),
            repairable=len(repairable), false_success=sum(r["modes"][mode]["false_success"] for r in results),
            protected_failures=sum(not r["modes"][mode]["protected_integrity"] for r in results))
    return dict(dataset="repair_cases_v1", oracle="independent exact schedule checks",
        runtime_summary={"false_completions": sum(r["scripted_runtime"]["false_completion"] for r in results),
                         "completed_scripts": len(results)},
        metrics_note="Group coverage is the fraction of declared interests represented by exact tags, not satisfaction. Repair denominator excludes blocked, research, valid and no-draft cases.",
        comparison="Identical frozen inputs and solver budgets for direct engine comparison. Each case also runs a scripted LangGraph tool loop. No external calls.",
        summary=summary, cases=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = run()
    data["source_sha"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    data["dataset_sha256"] = hashlib.sha256(Path(__file__).with_name("repair_cases_v1.py").read_bytes()).hexdigest()
    data["grader_sha256"] = hashlib.sha256(Path(__file__).with_name("repair_cases_v1.py").read_bytes()).hexdigest()
    data["tracked_dirty"] = bool(subprocess.check_output(["git", "status", "--porcelain"], text=True).strip())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
