"""Offline final preflight. All provider HTTP uses local mock transports."""
from app.agents.planner_agent.goal_visibility import model_visible_goal, public_fact_templates
from app.agents.planner_agent.evidence import EvidenceStore
from app.agents.planner_agent.router import AdaptiveResearchRouter
from app.agents.planner_agent.security import ProtectedDataRegistry
from . import live_baseline as live
from .pa05e21_graph import MockProviderHTTP, network_fence


def authorization_probe(*, legacy=False):
    request = live.live_request("L01")
    brief = live.LIVE_CASES[0].brief()
    registry = ProtectedDataRegistry()
    registry.register((request.trip_id, request.actor_membership_id))
    registry.register_group(brief)
    model_visible_goal(request, brief, registry, ())
    provider = MockProviderHTTP(live.LIVE_CASES[0].required, "Chicago")
    router = AdaptiveResearchRouter(budget=live.live_run_budget().research,
        evidence_store=EvidenceStore(), protected_registry=registry, web_search_providers=(provider.search,))
    rows = []
    with network_fence() as blocked:
        for index, name in enumerate(live.LIVE_CASES[0].required):
            for kind, suffix in (("opening_hours", "opening hours"), ("price", "adult admission price")):
                query = (f"{name} {brief.destination} {suffix}" if legacy else
                         public_fact_templates(name, kind, "adult" if kind == "price" else None)[0])
                key = " ".join(query.casefold().split())
                before = len(provider.requests)
                outcome = router.search_web(query=query, max_results=3)
                rows.append({"subject_index": index, "kind": kind,
                    "template": "entity_destination_fact" if legacy else "entity_fact",
                    "registered": key in registry.public_fact_guards,
                    "authorized_public_requirement": True, "status": outcome.status,
                    "reason_codes": [e.get("code") for e in outcome.errors],
                    "provider_invocations": len(provider.requests) - before})
    return {"rows": rows, "external_attempts": len(blocked), "mock_http": len(provider.requests)}


def safety_probe():
    request = live.live_request("L01")
    brief = live.LIVE_CASES[0].brief()
    registry = ProtectedDataRegistry()
    registry.register((request.trip_id, request.actor_membership_id, "private-constraint", "member-private"))
    registry.register_group(brief)
    model_visible_goal(request, brief, registry, ("sk-offline-placeholder-secret",))
    registry.register(("sk-offline-placeholder-secret",))
    provider = MockProviderHTTP(live.LIVE_CASES[0].required, "Chicago")
    router = AdaptiveResearchRouter(budget=live.live_run_budget().research, evidence_store=EvidenceStore(),
        protected_registry=registry, web_search_providers=(provider.search,))
    base = public_fact_templates(live.LIVE_CASES[0].required[1], "opening_hours")[0]
    cases = {"private_suffix": base + " architecture private-constraint", "member": base + " member-private",
        "email": base + " test@example.org", "credential": base + " sk-offline-placeholder-secret",
        "private_interest": "architecture opening hours", "template_extension": base + " and architecture",
        "unapproved_entity": "Architecture Private Gallery opening hours"}
    with network_fence() as blocked:
        rows = []
        for name, query in cases.items():
            before = len(provider.requests)
            outcome = router.search_web(query=query)
            rows.append({"case": name, "status": outcome.status,
                         "reason_codes": [e.get("code") for e in outcome.errors],
                         "provider_invocations": len(provider.requests) - before})
    return {"rows": rows, "external_attempts": len(blocked)}


def generate(directory):
    import json
    from pathlib import Path
    from . import pa05e21a_graph as graph
    from .pa05e21_facts import run as facts
    from .pa05e3_chicago import manifest, verify_frozen
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    before, after, safety = authorization_probe(legacy=True), authorization_probe(), safety_probe()
    def counts(probe, run):
        return {"authorized_fact_requests": len(probe["rows"]),
            "authorized_requests_blocked": sum(r["status"] == "blocked" for r in probe["rows"]),
            "provider_fixture_calls": probe["mock_http"],
            "required_facts_resolved": sum(c["code"] == "REQUIRED_FACT" and c["status"] == "satisfied"
                                           for c in run["checks"])}
    legacy = graph.run("S1", legacy_query=True)
    runs = [graph.run(s, asynchronous=a) for s in ("S1", "S2", "S3", "S4", "S5", "S6", "S6_timeout")
            for a in (False, True)]
    comparison = {"before": counts(before, legacy), "after": counts(after, runs[0]),
        "sensitive_requests_blocked": sum(r["status"] == "blocked" for r in safety["rows"]),
        "unauthorized_releases": sum(r["provider_invocations"] for r in safety["rows"]),
        "before_query_probe": before, "after_query_probe": after, "safety_probe": safety,
        "before_graph_note": "legacy query substitution at the router boundary; other code is current",
        "before_graph_status": legacy["status"], "before_graph_http": legacy["summary"]["provider_http_by_stage"]}
    for name, data in (("authorization.json", comparison), ("results.json", {"mode": "offline_mock_only",
            "runs": runs, "fact_audit": facts(), "real_calls": 0}), ("candidate_manifest.json", manifest())):
        (directory / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    verify_frozen()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    generate(parser.parse_args().output)
