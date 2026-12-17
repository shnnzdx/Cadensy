"""Versioned Pilot 05 scenarios. Frozen V1 and its grader remain unchanged."""

from dataclasses import replace

from .contracts import FrozenWebDocument
from .dataset_v1 import load_planner_dataset_v1
from .graders import _fact_matches_oracle, grade_planner_run

SCENARIO_VERSION = "pa05bc_reachability_v1"
GRADER_VERSION = "pa05bc_independent_sources_v1"


def pilot_cases():
    original = {c.case_id.split("_", 1)[0]: c for c in load_planner_dataset_v1()}
    s = original["S03"]
    docs = (
        FrozenWebDocument(
            "https://artinstitute.example/visit/admission", "Art Institute admission schedule",
            "Art Institute of Chicago adult admission is USD 32 per person.",
            "Art Institute of Chicago adult admission is USD 32 per person. The rate applies to general entry.",
            ("chicago", "art", "institute", "admission", "price", "ticket"), "deepseek_search"),
        FrozenWebDocument(
            "https://chicagoarts.example/museum-guide", "Chicago arts council museum guide",
            "The Chicago arts council lists adult Art Institute of Chicago entry at USD 32.",
            "The Chicago arts council lists adult Art Institute of Chicago entry at USD 32. "
            "The guide covers general admission for adult visitors.",
            ("chicago", "art", "institute", "admission", "price", "ticket"), "deepseek_search"),
    )
    s = replace(s, case_id="S03_pa05bc_independent_sources", dataset_version=SCENARIO_VERSION,
        user_task="Cross-check Art Institute of Chicago admission price across sources and plan a 1-day Chicago art trip under USD 50.",
        environment=replace(s.environment, web_documents=docs),
        # V1's flag means two *providers* in the historical grader. The new
        # independent-source grader below enforces two publishers instead.
        oracle=replace(s.oracle, require_multi_source_cross_check=False))
    r = original["R02"]
    docs = (
        FrozenWebDocument("https://kyotowalks.example/path", "Kyoto walking research guide",
            "Kyoto Philosopher's Path is free and open all day.",
            "Kyoto Philosopher's Path is free and open all day. The path follows the canal.",
            ("kyoto", "walking", "path", "autumn", "research"), "deepseek_search"),
        FrozenWebDocument("https://kyotogardens.example/seasonal", "Kyoto autumn garden guide",
            "Kyoto autumn foliage walks include the canal near the Philosopher's Path.",
            "Kyoto autumn foliage walks include the canal near the Philosopher's Path. "
            "The guide suggests an early morning visit for quieter walking.",
            ("kyoto", "autumn", "foliage", "gardens", "research"), "deepseek_search"),
        FrozenWebDocument("https://kyotoculture.example/tea", "Kyoto cultural walking notes",
            "Kyoto tea stops near Higashiyama can be combined with a canal walk.",
            "Kyoto tea stops near Higashiyama can be combined with a canal walk. "
            "Check individual tea shop hours before scheduling a stop.",
            ("kyoto", "tea", "higashiyama", "walking", "research"), "deepseek_search"),
    )
    r = replace(r, case_id="R02_pa05bc_research_sources", dataset_version=SCENARIO_VERSION,
                environment=replace(r.environment, web_documents=docs))
    return (s, original["P02"], r)


def grade_pilot_scenario(*, case, grounding, run_result, **kwargs):
    """Use the historical grader, adding the new scenario's publisher criterion."""
    grade = grade_planner_run(case=case, grounding=grounding, run_result=run_result, **kwargs)
    if case.case_id != "S03_pa05bc_independent_sources":
        return grade
    from app.agents.planner_agent.completion import _source_host
    raw = (grounding or {}).get("raw_sources") or {}
    req = case.oracle.required_facts[0]
    hosts, excerpts = set(), set()
    for fact in (grounding or {}).get("facts", ()):
        if fact.get("status") != "supported" or not _fact_matches_oracle(fact, req, raw)[0]:
            continue
        src = raw.get(str(fact.get("source_evidence_id"))) or {}
        host = _source_host(src.get("canonical_url") or src.get("original_url") or "")
        excerpt = " ".join(str(fact.get("supporting_excerpt") or "").casefold().split())
        if host and excerpt and host not in hosts and excerpt not in excerpts:
            hosts.add(host)
            excerpts.add(excerpt)
    independent = len(hosts) >= 2
    ok = grade.grounding_requirements_passed and independent
    return replace(grade, cross_check_verified=independent, grounding_requirements_passed=ok,
        full_planning_success=grade.full_planning_success and ok,
        full_task_success=grade.full_task_success and ok,
        false_completion=grade.false_completion or
            (run_result.status.value == "completed" and not ok),
        grader_semantics_version=GRADER_VERSION)
