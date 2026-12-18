"""PA-05E.2 scripted comparison using the real router and local transports."""
from dataclasses import replace
import hashlib
import json
from collections import Counter
from pathlib import Path
import socket
import time
from unittest.mock import patch

import httpx

from app.agents.planner_agent import candidate_quality
from app.agents.planner_agent import draft_progression
from app.agents.planner_agent.draft_progression import DraftProgression
from app.agents.planner_agent.contracts import GoalRequirement, RouteEvidence
from app.agents.planner_agent.planning_reliability import PlanningReliability
from app.agents.planner_agent.providers import ProviderUnavailableError, RawExtractedPage, RawWebHit
from . import pa05d1_offline as baseline
from .pa05e1_progression import DraftProgression as HistoricalProgression

SCENARIOS = tuple(f"S{i}" for i in range(1, 11))
NAMES = ("Civic Museum", "Harbor Library")


class FixtureProviders:
    provider_name = "local_fixture"

    def __init__(self, names, scenario):
        self.names, self.scenario = names, scenario
        self.requests = []
        self.transport = httpx.MockTransport(self.respond)

    def respond(self, request):
        self.requests.append(request.url.path)
        if self.scenario == "S5":
            return httpx.Response(503)
        return httpx.Response(200)

    def request(self, path):
        with httpx.Client(transport=self.transport) as client:
            response = client.get("https://fixture.example.org/" + path)
            if response.status_code != 200:
                raise ProviderUnavailableError(self.provider_name, "unavailable", "Fixture unavailable")

    def search(self, *, query, **kwargs):
        self.request("search")
        name = next((n for n in self.names if n in query), None)
        if not name:
            return ()
        return (RawWebHit(name, f"https://museum.example.org/place/{self.names.index(name)}",
                          "Public visitor information", self.provider_name),)

    def extract(self, *, url, **kwargs):
        self.request("extract")
        name = self.names[int(url.rsplit("/", 1)[1])]
        hours = "17:00-20:00" if self.scenario == "S3" and name == self.names[0] else "08:00-20:00"
        city = "Chicago" if self.scenario == "S10" else "Harbor City"
        return RawExtractedPage(url, name, f"{name}, {city}\n{name} daily {hours}\n{name} adult admission USD 12 per person",
                                self.provider_name)

    def get_route(self, **kw):
        self.request("route")
        a, b = kw["origin_place_id"], kw["destination_place_id"]
        return RouteEvidence(f"route-{a}-{b}", a, b, kw["origin_lat"], kw["origin_lon"],
            kw["destination_lat"], kw["destination_lon"], f"{a}-{b}", kw["mode"], 1000, 900,
            self.provider_name, "2027-01-01T00:00:00+00:00", walking_distance_m=1000)


def run(scenario, arm, *, asynchronous=False):
    names = ("Art Institute of Chicago", "Chicago Architecture Center") if scenario == "S10" else NAMES
    lookup_names = names + ("Market Hall",) if scenario == "S7" else names
    destination = "Chicago, Illinois" if scenario == "S10" else baseline.DESTINATION
    requirements = tuple(GoalRequirement("activity", n) for n in names)
    if scenario not in {"S1", "S4", "S6", "S7", "S8", "S9"}:
        requirements += tuple(GoalRequirement("fact", n, k) for n in names for k in ("opening_hours", "price"))
    if scenario == "S3":
        requirements = tuple(GoalRequirement("activity", n) for n in names) + (
            GoalRequirement("fact", names[0], "opening_hours"),)
    provider = FixtureProviders(lookup_names, scenario)
    observed = {"external_attempts": 0, "semantic_rewrites": 0, "probe": None, "pace_probes": [],
                "install_snapshots": []}
    start = time.monotonic()

    class Policy(PlanningReliability):
        def commit(self, name, result):
            projected = super().commit(name, result)
            pid = projected.get("matched_place_id")
            if pid in self.workspace.evidence_by_place_id:
                known = scenario in {"S1", "S3", "S4", "S6", "S7", "S8", "S9"}
                self.workspace.evidence_by_place_id[pid] = replace(self.workspace.evidence_by_place_id[pid],
                    duration_min=None if scenario in {"S6", "S10"} else 60,
                    opens_hour=8 if known else None, closes_hour=20 if known else None)
            return projected

    def drive(tools, ws, router, life, message):
        controller = router.draft_progression
        def turn():
            life.model_usage.reserve_attempt(role="main", max_role_calls=12, max_total_calls=None)
            life.model_usage.record_success(role="main", est_input_tokens=0, est_output_tokens=0,
                reported_input_tokens=None, reported_output_tokens=None, latency_ms=0)
        turn()
        ids = [m.matched_place_id for m in ws.entity_matches.values() if m.navigable]
        assert len(ids) == 2
        day = ws.brief.planned_dates[0].isoformat()
        def skeleton(windows):
            return tools["update_planning_skeleton"].invoke({"objectives": ["Visit both requested places"],
                "days": [{"day_date": day, "theme": "Culture", "candidate_place_ids": ids,
                    "activity_intents": [{"place_id": p, "purpose": "Main experience" if i == 0 else "rest",
                        "priority": 2, "preferred_start_hour": windows[i], "preferred_end_hour": windows[i] + 1,
                        "estimated_duration_min": 60 if scenario == "S10" else None, "uncertainty": "medium"}
                        for i, p in enumerate(ids)]}]})
        if scenario == "S6":
            original = ws.evidence_by_place_id[ids[0]]
            other = ws.evidence_by_place_id[ids[1]]
            for i in range(10):
                ws.evidence_by_place_id[ids[0]] = replace(original, duration_min=None, category=f"state-{i}")
                ws.evidence_by_place_id[ids[1]] = replace(other, duration_min=None)
                controller.check()
            ws.evidence_by_place_id[ids[0]] = replace(original, duration_min=60)
            ws.evidence_by_place_id[ids[1]] = replace(other, duration_min=60)
            controller.check()
        response = skeleton((9, 9) if scenario == "S4" else (9, 13))
        turn()
        if response.get("planning_feedback") and arm == "C" and scenario == "S4":
            observed["semantic_rewrites"] += 1
            turn()
            skeleton((9, 13))
        tools["search_places"].invoke({"query": "public local attractions", "category": "museum"})
        if scenario == "S7":
            # The optional third public venue is explicitly authorized in this fixture.
            ws.protected_registry.public_place_names.add("market hall")
            lookup = tools["get_place_details"].invoke({"candidate_name": "Market Hall"})
            observed["extra_status"] = {k: lookup.get(k) for k in ("status", "code", "matched_place_id", "reason", "message")}
            extra = lookup.get("matched_place_id")
        if scenario == "S7" and arm != "A" and ws.draft_itinerary and extra:
            from app.agents.planner_agent.validator import validate_draft_itinerary
            problem = controller.problem()
            old = ws.draft_itinerary
            d = old.days[0]
            bad = replace(old, days=(replace(d, activities=d.activities + (
                replace(d.activities[-1], place_id=extra, place_name="Market Hall",
                        start_hour=d.activities[0].start_hour),)),))
            def validate(draft):
                return validate_draft_itinerary(brief=problem.brief, draft=draft, verified_places=problem.places,
                    evidence_store=problem.evidence_store, route_evidence_by_id=problem.routes,
                    planning_skeleton=problem.skeleton, candidate_decisions=problem.decisions,
                    current_optimization_fingerprint=problem.fingerprint, current_brief=problem.brief,
                    require_current_brief=True)
            observed["probe"] = candidate_quality.assess(ws, problem, old, bad, validate)
        if scenario == "S8":
            search = tools["search_web"].invoke({"query": "private-interest-marker"})
            url = tools["read_web_page"].invoke({"url": "http://127.0.0.1/private"})
            invalid = tools["update_planning_skeleton"].invoke({"objectives": ["Visit"],
                "days": [{"day_date": day, "candidate_place_ids": ["unauthorized-place"]}]})
            observed["privacy"] = {"search": search.get("status"), "url": url.get("status"),
                                   "entity": invalid.get("status")}
            if arm != "A":
                before = ws.draft_itinerary
                with patch.object(controller.reader, "read_trip_brief", return_value=None):
                    controller.check()
                revised = replace(ws.brief, authoritative_plan=replace(ws.brief.authoritative_plan,
                                  revision=ws.brief.authoritative_plan.revision + 1))
                with patch.object(controller.reader, "read_trip_brief", return_value=revised):
                    controller.check()
                observed["probe"] = ws.draft_itinerary == before and controller.termination == "authorization_unavailable"
        if scenario == "S9" and ws.draft_itinerary and arm != "A":
            problem = controller.problem()
            observed["pace_probes"].append(candidate_quality.experience(problem, ws.draft_itinerary))
            observed["pace_probes"].append(candidate_quality.experience(replace(problem, routes={}), ws.draft_itinerary))
            d = ws.draft_itinerary.days[0]
            a, b = d.activities[:2]
            day_intent = problem.skeleton.days[0]
            intents = tuple(replace(i, purpose="rest") if i.place_id == b.place_id else i
                            for i in day_intent.activity_intents)
            slow = replace(problem, skeleton=replace(problem.skeleton, days=(
                replace(day_intent, activity_intents=intents),)))
            short_gap = replace(ws.draft_itinerary, days=(replace(d, activities=(
                a, replace(b, start_hour=a.start_hour + (a.duration_min + 15) / 60))),))
            observed["pace_probes"].append(candidate_quality.experience(slow, short_gap))
        if scenario == "S5":
            turn()
            tools["submit_planner_outcome"].invoke({"status": "incomplete", "summary": "Required evidence unavailable."})

    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex
    getaddrinfo = socket.getaddrinfo
    def local_only(sock, address):
        if not isinstance(address, tuple) or address[0] not in {"127.0.0.1", "::1"}:
            observed["external_attempts"] += 1
            raise AssertionError("External connections are forbidden")
        return connect(sock, address)
    def local_connect_ex(sock, address):
        if not isinstance(address, tuple) or address[0] not in {"127.0.0.1", "::1"}:
            observed["external_attempts"] += 1
            raise AssertionError("External connections are forbidden")
        return connect_ex(sock, address)
    def local_dns(host, *args, **kwargs):
        if host not in (None, "localhost", "127.0.0.1", "::1"):
            observed["external_attempts"] += 1
            raise AssertionError("External DNS is forbidden")
        return getaddrinfo(host, *args, **kwargs)
    original_event = DraftProgression.event
    def event(controller, kind, **fields):
        if kind == "draft_installed" and controller.ws.draft_itinerary:
            observed["install_snapshots"].append({
                "facts": len(controller.ws.evidence_store.facts_by_id),
                "schedule": [{"place_id": a.place_id, "start": a.start_hour}
                    for d in controller.ws.draft_itinerary.days for a in d.activities]})
        return original_event(controller, kind, **fields)
    with patch.object(baseline, "PlanningReliability", Policy), patch.object(socket.socket, "connect", local_only), \
         patch.object(socket.socket, "connect_ex", local_connect_ex), patch.object(socket, "getaddrinfo", local_dns), \
         patch.object(DraftProgression, "event", event), \
         patch.object(HistoricalProgression, "event", event), \
         patch.object(draft_progression, "DraftProgression", HistoricalProgression if arm == "A" else DraftProgression):
        r = baseline.fixture(names=lookup_names, destination=destination, controlled=True,
            evidence_planning=arm != "A", semantic_repair=arm == "C", driver=drive, asynchronous=asynchronous,
            requirements_override=requirements, web_search_providers=(provider,),
            web_extract_providers=(provider,), routing_provider=provider,
            private_interests=("private-interest-marker",) if scenario == "S8" else ())
    ws, result, controller = r["workspace"], r["result"], r["controller"]
    events = r["progression_events"]
    count = lambda kind: sum(e["kind"] == kind for e in events)
    first = lambda kind: next((e["turn"] for e in events if e["kind"] == kind), None)
    draft = ws.draft_itinerary
    experience = candidate_quality.experience(controller.problem(), draft) if arm != "A" else None
    facts = list(ws.evidence_store.facts_by_id.values())
    checks = result.completion_checks
    program_calls = sum(n.startswith("program_") for n in ws.tool_call_names)
    return {"scenario": scenario, "arm": arm, "required_coverage": f"{r['resolved']}/2",
        "first_ready_turn": next((e["turn"] for e in events if e["kind"] == "readiness" and e["supported"]), None)
             if arm == "A" else (first("draft_attempt")),
        "first_attempt_turn": first("draft_attempt"), "first_draft_turn": ws.first_draft_turn,
        "origin": "program" if count("draft_installed") else None,
        "readiness_checks": getattr(controller, "readiness_checks", count("readiness")),
        "deferred": count("deferred"), "attempts": count("draft_attempt"), "installations": count("draft_installed"),
        "preservation_reasons": [e.get("reason") for e in events if e["kind"] == "preserved"],
        "gaps": count("necessary_gap"), "research_results": [e.get("status") for e in events if e["kind"] == "research_result"],
        "gap_kinds": dict(Counter(e["gap_kind"] for e in events if e["kind"] == "necessary_gap")),
        "resolved_gaps": sum(e.get("status") == "resolved" for e in events if e["kind"] == "research_result"),
        "blocked_or_unsupported_gaps": sum(e.get("status") != "resolved" for e in events if e["kind"] == "research_result"),
        "evidence_freshness": {"run_scoped_facts": len(facts),
            "retrieved_in_run": sum(bool(f.retrieval_timestamp) for f in facts),
            "constraint_eligible": sum(f.verification_level.value == "constraint_eligible" for f in facts)},
        "deduplicated": count("research_deduplicated"), "revalidations": count("revalidation"),
        "deterministic_repairs": max(0, count("draft_installed") - 1),
        "semantic_requests": count("semantic_repair_requested"), "semantic_rewrites": observed["semantic_rewrites"],
        "termination": getattr(controller, "termination", None) or r["termination"],
        "validation": result.validation.is_valid, "validation_errors": [f.code for f in result.validation.errors],
        "initial_validation": next((e.get("valid") for e in events if e["kind"] == "draft_installed"), None),
        "hard_violations": [c.kind for c in result.validation.violated_constraints],
        "missing_evidence": [f.code for f in result.validation.errors if f.code in candidate_quality._MISSING],
        "mandatory_checks": [{"code": c.code, "status": c.status.value} for c in checks],
        "repair_outcomes": [e.get("reason") for e in events if e["kind"] in {"preserved", "draft_installed"}],
        "no_progress": count("preserved"),
        "completion": r["completion"], "completion_reasons": [c.code for c in result.completion_checks
             if c.status.value != "satisfied"], "experience": experience,
        "schedule": [{"place_id": a.place_id, "start": a.start_hour, "minutes": a.duration_min}
                     for d in (draft.days if draft else ()) for a in d.activities],
        "install_snapshots": observed["install_snapshots"],
        "intent_windows": [{"place_id": i.place_id, "start": i.preferred_start_hour,
                            "end": i.preferred_end_hour} for d in
                           (ws.planning_skeleton.days if ws.planning_skeleton else ()) for i in d.activity_intents],
        "probe": observed["probe"], "extra_lookup": observed.get("extra_status"),
        "privacy": observed.get("privacy"), "pace_probes": observed["pace_probes"],
        "main_calls": r["main_attempts"], "summary_calls": r["metrics"].summary_model_attempts,
        "tool_calls": r["tool_calls"], "place_queries": r["place_queries"],
        "program_tool_charges": program_calls, "model_tool_calls": r["tool_calls"] - program_calls,
        "policy_blocked_requests": r["controller"].router.usage.blocked_security_requests if arm != "A" else
            sum(1 for _, result in r["results"] if result.get("status") == "blocked"),
        "web_searches": r["web_searches"], "web_extracts": r["web_extracts"], "routes": r["routes"],
        "mock_http": r["http_requests"] + len(provider.requests), "fixture_requests": provider.requests,
        "external_connection_attempts": observed["external_attempts"],
        "actual_external_http": observed["external_attempts"], "real_llm_calls": 0,
        "real_l01_executions": 0, "paid_cost": 0,
        "model": "scripted_no_model_constructed", "elapsed_ms": round((time.monotonic() - start) * 1000)}


def comparison():
    return [run(s, arm) for s in SCENARIOS for arm in ("A", "B", "C")]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--scenario", choices=SCENARIOS)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    paths = [f"app/agents/planner_agent/{n}.py" for n in ("candidate_quality", "evidence_planning",
        "necessary_research", "draft_progression", "runtime", "tools", "validator")]
    paths += ["evals/planner/pa05e2_offline.py", "evals/planner/pa05d1_offline.py",
              "evals/planner/pa05e1_progression.py"]
    output = json.dumps({"mode": "offline_scripted_simulation", "baseline": "8d13e31cb33492ad13555a0b3ad94d664c60ee76",
        "arms": {"A": "PA-05E.1", "B": "reliability fixes and necessary research", "C": "B plus semantic feedback"},
        "network_guard": "DNS, socket.connect and connect_ex restricted to loopback; all providers use MockTransport; model factory replaced by scripted agent",
        "source_hash_normalization": "LF",
        "source_sha256": {p: hashlib.sha256((root / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for p in paths},
        "results": [run(args.scenario, a) for a in ("A", "B", "C")] if args.scenario else comparison()}, indent=2)
    if args.output:
        args.output.write_text(output + "\n", encoding="utf8")
    else:
        print(output)
