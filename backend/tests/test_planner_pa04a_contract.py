"""PA-04A completion and read-only product contract checks."""
import asyncio
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage

from app.agents.planner_agent import completion
from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader, InMemoryTripFactsReader
from app.agents.planner_agent.contracts import (
    ConstraintEvaluationStatus as Status, CostKind, GoalRequirement, HardConstraintSpec,
    PlannerOutcomeStatus, PlannerRequest,
)
from app.agents.planner_agent.runtime import run_planner_agent, run_planner_agent_async
from app.agents.planner_agent.tools import PlanningWorkspace
from app.agents.planner_agent.snapshot import export_run_snapshot, restore_workspace_from_snapshot
from app.agents.planner_agent.validator import validate_draft_itinerary
from app.domain.plans.draft_mapping import PublicationContext, map_draft_for_review, map_activity_for_preview, product_disclosures
from tests.test_planner_pa03d_repair import setup_case
from tests.test_planner_agent_pa01 import ScriptedChatModel


def run_valid(goal="Plan a day", requirements=(), asynchronous=False, submit=True):
    _, p, draft, reader, places, _, _ = setup_case("valid")
    day = draft.days[0]
    a = day.activities[0]
    calls = [("search_places", {}), ("update_draft_itinerary", {"days": [{
        "day_index": 1, "day_date": day.day_date.isoformat(), "theme": "",
        "activities": [{"place_id": a.place_id, "start_hour": a.start_hour, "duration_min": a.duration_min}],
    }]}), ("validate_draft_itinerary", {})]
    if submit:
        calls.append(("submit_planner_outcome", {"status": "completed", "summary": "Ready"}))
    model = ScriptedChatModel(responses=[AIMessage(content="", tool_calls=[
        {"id": str(i), "name": n, "args": args}]) for i, (n, args) in enumerate(calls)]
        + [AIMessage(content="Done")])
    request = PlannerRequest(p.brief.trip_id, "actor", goal, requirements=requirements)
    fn = run_planner_agent_async if asynchronous else run_planner_agent
    result = fn(request, model=model, trip_reader=reader, place_reader=places)
    return (asyncio.run(result) if asynchronous else result), p, reader


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("submit", [False, True])
def test_required_fact_blocks_all_completion_paths(asynchronous, submit):
    result, _, _ = run_valid("Cross-check Fixture 0 admission price across search providers and plan a day",
                             asynchronous=asynchronous, submit=submit)
    assert result.validation.is_valid
    assert result.status is PlannerOutcomeStatus.INCOMPLETE
    assert result.completion_checks[0].status is Status.INSUFFICIENT_DATA
    assert product_disclosures(result)


def test_supported_activity_and_optional_interest():
    result, _, _ = run_valid("Plan a day", (GoalRequirement("activity", "a"),))
    assert result.status is PlannerOutcomeStatus.COMPLETED
    result, _, _ = run_valid("Plan a day with a preference for gardens")
    assert result.status is PlannerOutcomeStatus.COMPLETED
    for req in (GoalRequirement("activity", "missing"), GoalRequirement("unsupported", "unknown")):
        result, _, _ = run_valid("Plan a day", (req,))
        assert result.status is PlannerOutcomeStatus.INCOMPLETE
    result, _, _ = run_valid("Research an unsupported personal task and plan a day")
    assert result.status is PlannerOutcomeStatus.INCOMPLETE


def test_fact_requires_grounded_independent_current_sources():
    _, p, draft, _, _, ws, _ = setup_case("valid")
    name = p.places["a"].name
    req = (GoalRequirement("fact", name, "price", 2, "adult"),)
    ws.draft_itinerary = draft
    def record(provider, url, amount=32, date=None):
        text = f"{name} adult admission USD {amount} per person. {provider} ticket information."
        hit = ws.evidence_store.register_web_hit(title=name, url=url, snippet=text, source_provider=provider)
        return ws.evidence_store.record_candidate_fact(subject_place_id="a", fact_type="price",
            value=amount, source_evidence_id=hit.evidence_id, supporting_excerpt=text,
            currency="USD", unit="per_person", audience="adult", subject_entity_name=name,
            verified_entity_names=(name,), applicable_date=date)[0]
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA
    record("one", "https://one.example/price")
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA
    record("two", "https://two.example/price")
    assert completion.evaluate_requirements(req, ws)[0].status is Status.SATISFIED
    record("three", "https://three.example/price", 40)
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA
    ws.evidence_store.facts_by_id.clear()
    ws.evidence_store.conflicts_by_id.clear()
    record("one", "https://one.example/price", date="2000-01-01")
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA


@pytest.mark.parametrize("params, expected", [
    ({"max_total_per_person": 1}, Status.VIOLATED),
    ({"max_total_per_person": 100}, Status.INSUFFICIENT_DATA),
    ({"currency_unverified": True}, Status.INSUFFICIENT_DATA),
    ({}, Status.INSUFFICIENT_DATA),
])
def test_required_budget_unknown_never_satisfied(params, expected):
    _, p, draft, _, _, _, _ = setup_case("valid")
    places = dict(p.places)
    places["a"] = replace(places["a"], price_per_person=None if params.get("max_total_per_person") != 1 else 10)
    brief = replace(p.brief, hard_constraints=(HardConstraintSpec("budget", "budget_ceiling", params, "private"),))
    report = validate_draft_itinerary(brief=brief, draft=draft, verified_places=places)
    assert not report.is_valid and report.constraint_evaluations[0].status is expected


def test_product_mapping_authorization_freshness_and_loss():
    result, p, _ = run_valid()
    ctx = PublicationContext(p.brief.trip_id, p.brief.authoritative_plan.revision, True, True, False,
                             p.brief.currency, "actor", p.brief, result.effective_evidence_fingerprint)
    preview = map_draft_for_review(result, p.places, ctx)
    assert preview.eligible_for_publication_review
    assert preview.activities[0].place_id == "a"
    for bad in (replace(ctx, organizer_authorized=False), replace(ctx, organizer_preferences_ready=False),
                replace(ctx, existing_active_items=True), replace(ctx, actor_id="other"),
                replace(ctx, current_brief=replace(p.brief, participant_count=99))):
        assert not map_draft_for_review(result, p.places, bad).eligible_for_publication_review
    assert not map_draft_for_review(replace(result, status=PlannerOutcomeStatus.INCOMPLETE),
                                    p.places, ctx).eligible_for_publication_review
    assert not map_draft_for_review(result, {"a": replace(p.places["a"], price_per_person=999)}, ctx
                                    ).eligible_for_publication_review
    day = result.draft_itinerary.days[0]
    for kind in (CostKind.UNKNOWN, CostKind.RANGE):
        a = replace(day.activities[0], cost_kind=kind, cost_lower_bound=5, cost_upper_bound=10,
                    cost_upper_reliable=kind is CostKind.RANGE)
        changed = replace(result, draft_itinerary=replace(result.draft_itinerary,
                          days=(replace(day, activities=(a,)),)))
        preview = map_draft_for_review(changed, p.places, ctx)
        assert not preview.eligible_for_publication_review
        mapped, issues, disclosures = map_activity_for_preview(day, a, p.places["a"], p.brief.currency)
        assert mapped.price_per_person is None and disclosures
        assert ("cost_range" in issues) == (kind is CostKind.RANGE)
    foreign = replace(day.activities[0], cost_currency="EUR")
    changed = replace(result, draft_itinerary=replace(result.draft_itinerary,
                      days=(replace(day, activities=(foreign,)),)))
    preview = map_draft_for_review(changed, p.places, ctx)
    assert not preview.eligible_for_publication_review
    mapped, issues, _ = map_activity_for_preview(day, foreign, p.places["a"], p.brief.currency)
    assert mapped.price_per_person is None and mapped.currency == "EUR" and "currency" in issues


def test_snapshot_keeps_caller_requirements_and_reauthorizes():
    _, p, _, reader, _, ws, _ = setup_case("valid")
    ws.completion_requirements = (GoalRequirement("fact", "a", "price", 2),)
    snapshot = export_run_snapshot(workspace=ws, goal="Plan a day")
    restored, _ = restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
        expected_actor_membership_id="actor", trip_reader=reader)
    assert restored.completion_requirements == ws.completion_requirements
    assert completion.evaluate_requirements(restored.completion_requirements, restored)[0].status is Status.INSUFFICIENT_DATA
    reader._allowed[p.brief.trip_id].clear()
    with pytest.raises(Exception):
        restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
            expected_actor_membership_id="actor", trip_reader=reader)


def test_itinerary_revision_fences_preview_and_snapshot():
    result, p, reader = run_valid()
    _, _, _, _, _, ws, _ = setup_case("valid")
    snapshot = export_run_snapshot(workspace=ws, goal="Plan a day")
    changed = replace(p.brief, authoritative_plan=replace(p.brief.authoritative_plan,
        itinerary_revision=p.brief.authoritative_plan.itinerary_revision + 1))
    ctx = PublicationContext(p.brief.trip_id, p.brief.authoritative_plan.revision, True, True, False,
                             p.brief.currency, "actor", changed)
    assert not map_draft_for_review(result, p.places, ctx).eligible_for_publication_review
    reader._briefs[p.brief.trip_id] = changed
    restored, _ = restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
        expected_actor_membership_id="actor", trip_reader=reader)
    assert restored.snapshot_stale


@pytest.mark.parametrize("reason", ["budget_exhausted", "deadline_exceeded", "caller_cancelled"])
def test_interrupted_run_cannot_complete(reason):
    from app.agents.planner_agent.contracts import ExecutionTerminationReason
    from app.agents.planner_agent.runtime import _finalize_outcome
    from app.agents.planner_agent.tools import ProposedOutcome
    result, _, _ = run_valid()
    _, _, draft, _, _, ws, _ = setup_case("valid")
    ws.proposed_outcome = ProposedOutcome(PlannerOutcomeStatus.COMPLETED, "Ready")
    metrics = replace(result.metrics, termination_reason=ExecutionTerminationReason(reason))
    final = _finalize_outcome(workspace=ws, final_validation=result.validation, task_plan=(),
        messages=[], budget_exhausted=reason == "budget_exhausted", metrics=metrics)
    assert final.status is not PlannerOutcomeStatus.COMPLETED


def test_unsupported_required_constraint_is_never_satisfied():
    _, p, draft, _, _, _, _ = setup_case("valid")
    brief = replace(p.brief, hard_constraints=(HardConstraintSpec("unknown", "unsupported", {}, ""),))
    report = validate_draft_itinerary(brief=brief, draft=draft, verified_places=p.places)
    assert not report.is_valid and report.constraint_evaluations[0].status is Status.INSUFFICIENT_DATA


def test_unsubmitted_preferences_are_disclosed_without_blocking_initial_plan():
    from app.agents.planner_agent.runtime import _finalize_outcome
    result, p, _ = run_valid()
    _, _, _, _, _, ws, _ = setup_case("valid")
    ws.brief = replace(p.brief, unknown_facts=("member_preferences_incomplete",))
    final = _finalize_outcome(workspace=ws, final_validation=result.validation, task_plan=(),
        messages=[], budget_exhausted=False, metrics=result.metrics)
    assert final.status is PlannerOutcomeStatus.COMPLETED
    assert "Some participant preferences have not been submitted." in product_disclosures(final)


@pytest.mark.parametrize("visibility", ["everyone", "planning_only"])
def test_budget_disclosure_respects_visibility(visibility):
    from app.agents.planner_agent.runtime import _finalize_outcome
    result, _, _ = run_valid()
    _, p, draft, _, _, ws, _ = setup_case("valid")
    budget = HardConstraintSpec("private-budget", "budget_ceiling", {"max_total_per_person": 17.42},
                                "private", visibility=visibility)
    ws.brief = replace(p.brief, hard_constraints=(budget,))
    ws.evidence_by_place_id["a"] = replace(p.places["a"], price_per_person=None)
    report = validate_draft_itinerary(brief=ws.brief, draft=draft, verified_places=ws.evidence_by_place_id)
    final = _finalize_outcome(workspace=ws, final_validation=report, task_plan=(),
        messages=[], budget_exhausted=False, metrics=result.metrics)
    assert final.status is not PlannerOutcomeStatus.COMPLETED
    assert ("A required budget could not be verified." in product_disclosures(final)) == (visibility == "everyone")
    assert "17.42" not in repr(final) and "private-budget" not in repr(final)


def test_superseded_sources_and_applicability():
    _, p, _, _, _, ws, _ = setup_case("valid")
    name = p.places["a"].name
    req = (GoalRequirement("fact", name, "price", 2, "adult"),)
    store = ws.evidence_store
    def record(host, amount, published, audience="adult", day=None, days=None):
        text = f"{name} {audience} admission USD {amount} per person. Offer {host}."
        hit = store.register_web_hit(title=name, url=f"https://{host}.example/price", snippet=text,
                                     source_provider="search", published_at=published)
        return store.record_candidate_fact(subject_place_id="a", fact_type="price", value=amount,
            source_evidence_id=hit.evidence_id, supporting_excerpt=text, currency="USD", unit="per_person",
            audience=audience, applicable_date=day, applicable_days=days,
            subject_entity_name=name, verified_entity_names=(name,))[0]
    def status():
        return completion.evaluate_requirements(req, ws)[0].status
    record("one", 32, "2025-01-01")
    record("two", 32, "2025-01-01")
    assert status() is Status.SATISFIED
    record("three", 40, "2026-01-01")
    assert status() is Status.INSUFFICIENT_DATA
    record("four", 40, "2026-01-01")
    assert status() is Status.SATISFIED
    for change in ({"audience": "child"}, {"applicable_date": "2000-01-01"},
                   {"applicable_days": "weekend"}):
        original = dict(store.facts_by_id)
        store.facts_by_id = {k: replace(v, **change) for k, v in original.items()}
        assert status() is Status.INSUFFICIENT_DATA
        store.facts_by_id = original


def test_same_publisher_and_syndicated_excerpt_do_not_count_twice():
    _, p, _, _, _, ws, _ = setup_case("valid")
    name = p.places["a"].name
    req = (GoalRequirement("fact", name, "price", 2, "adult"),)
    store = ws.evidence_store
    for url, provider, suffix in (("https://museum.example/price", "a", "first"),
                                  ("https://museum.example/tickets", "b", "second")):
        text = f"{name} adult admission USD 32 per person. {suffix}"
        hit = store.register_web_hit(title=name, url=url, snippet=text, source_provider=provider)
        store.record_candidate_fact(subject_place_id="a", fact_type="price", value=32,
            source_evidence_id=hit.evidence_id, supporting_excerpt=text, currency="USD", unit="per_person",
            audience="adult", subject_entity_name=name, verified_entity_names=(name,))
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA
    _, _, _, _, _, other, _ = setup_case("valid")
    store = other.evidence_store
    text = f"{name} adult admission USD 32 per person."
    for host in ("first", "second"):
        hit = store.register_web_hit(title=name, url=f"https://{host}.example/price", snippet=text,
                                     source_provider=host)
        store.record_candidate_fact(subject_place_id="a", fact_type="price", value=32,
            source_evidence_id=hit.evidence_id, supporting_excerpt=text, currency="USD", unit="per_person",
            audience="adult", subject_entity_name=name, verified_entity_names=(name,))
    ws = other
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA


@pytest.mark.parametrize("change", ["remove", "replace", "time", "duration", "cost", "currency", "leg"])
def test_preview_rejects_changed_candidate_and_proof(change):
    result, p, _ = run_valid()
    ctx = PublicationContext(p.brief.trip_id, p.brief.authoritative_plan.revision, True, True, False,
                             p.brief.currency, "actor", p.brief, result.effective_evidence_fingerprint)
    assert map_draft_for_review(result, p.places, ctx).eligible_for_publication_review
    draft = result.draft_itinerary
    day, a = draft.days[0], draft.days[0].activities[0]
    if change == "remove":
        day = replace(day, activities=())
    elif change == "leg":
        day = replace(day, planned_legs=("changed",))
    else:
        field, value = {"replace": ("place_id", "other"), "time": ("start_hour", 14.0),
            "duration": ("duration_min", 25), "cost": ("cost_lower_bound", 999),
            "currency": ("cost_currency", "EUR")}[change]
        day = replace(day, activities=(replace(a, **{field: value}),))
    changed = replace(result, draft_itinerary=replace(draft, days=(day,)))
    assert not map_draft_for_review(changed, p.places, ctx).eligible_for_publication_review
    assert not map_draft_for_review(replace(result, completion_checks=(), validation=replace(
        result.validation, checked_activity_count=999)), p.places, ctx).eligible_for_publication_review
    assert not map_draft_for_review(result, p.places, replace(ctx,
        current_requirements=(GoalRequirement("activity", "different"),))).eligible_for_publication_review
    assert not map_draft_for_review(result, p.places, replace(ctx,
        current_evidence_fingerprint="changed")).eligible_for_publication_review


@pytest.mark.parametrize("kwargs", [dict(kind="secret-kind", subject="PRIVATE_CANARY"),
    dict(kind="fact", subject="PRIVATE_CANARY", fact_type="PRIVATE_FACT"),
    dict(kind="fact", subject="PRIVATE_CANARY", fact_type="price", audience="PRIVATE_AUDIENCE"),
    dict(kind="fact", subject="PRIVATE_CANARY", fact_type="price", min_independent_sources=999),
    dict(kind="activity", subject="PRIVATE_CANARY", fact_type="price")])
def test_invalid_requirements_and_snapshot_fail_closed(kwargs):
    import json
    _, p, _, reader, _, ws, _ = setup_case("valid")
    req = GoalRequirement(**kwargs)
    assert req.kind == "unsupported" and "PRIVATE" not in repr(req)
    ws.protected_registry.register(["PRIVATE_CANARY"])
    ws.completion_requirements = (req, GoalRequirement("fact", "PRIVATE_CANARY", "price"))
    snapshot = export_run_snapshot(workspace=ws, goal="Plan a day")
    assert "PRIVATE_CANARY" not in json.dumps(snapshot.planning_state, default=str)
    restored, _ = restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
        expected_actor_membership_id="actor", trip_reader=reader)
    assert all(c.status is Status.INSUFFICIENT_DATA for c in completion.evaluate_requirements(
        restored.completion_requirements, restored))


def test_runtime_required_fact_feedback_and_recovery():
    import re
    from langchain_core.messages import ToolMessage
    from app.agents.planner_agent.providers import RawWebHit
    _, p, draft, reader, places, _, _ = setup_case("valid")
    day, activity = draft.days[0], draft.days[0].activities[0]
    name = p.places["a"].name
    excerpt = f"{name} adult admission is 32 USD per person."

    class Search:
        provider_name = "test_search"
        def search(self, **kwargs):
            return (RawWebHit(name, "https://museum.example/price", excerpt, self.provider_name),)

    def call(name, args, n):
        return AIMessage(content="", tool_calls=[{"id": str(n), "name": name, "args": args}])

    class RecoveringModel(ScriptedChatModel):
        saw_feedback: bool = False
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            if self.call_index == 3:
                self.saw_feedback = any(isinstance(m, ToolMessage) and
                    "REQUIRED_FACT" in str(m.content) for m in messages)
            if self.call_index == 4:
                hit = next((re.search(r"ev-web-[a-f0-9]+", str(m.content)) for m in reversed(messages)
                            if isinstance(m, ToolMessage) and m.name == "search_web"), None)
                assert hit
                self.responses[4] = call("record_research_fact", {"subject_place_id": "a", "fact_type": "price",
                    "value": 32, "source_evidence_id": hit.group(), "supporting_excerpt": excerpt,
                    "currency": "USD", "unit": "per_person", "audience": "adult"}, 4)
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    responses = [call("search_places", {}, 0), call("update_draft_itinerary", {"days": [{
        "day_index": 1, "day_date": day.day_date.isoformat(), "theme": "", "activities": [{
            "place_id": activity.place_id, "start_hour": activity.start_hour,
            "duration_min": activity.duration_min}]}]}, 1), call("validate_draft_itinerary", {}, 2),
        call("search_web", {"query": f"{name} admission price"}, 3), AIMessage(content="placeholder"),
        call("validate_draft_itinerary", {}, 5), call("submit_planner_outcome", {"status": "completed", "summary": "Ready"}, 6),
        AIMessage(content="Done")]
    request = PlannerRequest(p.brief.trip_id, "actor", "Plan a day", requirements=(GoalRequirement("fact", name, "price", 1, "adult"),))
    model = RecoveringModel(responses=responses)
    result = run_planner_agent(request, model=model, trip_reader=reader, place_reader=places,
                               web_search_providers=(Search(),))
    assert model.saw_feedback
    assert result.status is PlannerOutcomeStatus.COMPLETED, result.completion_checks
    assert result.completion_checks[0].status is Status.SATISFIED
    # A model that submits immediately after a feasible draft still cannot complete.
    model = ScriptedChatModel(responses=responses[:3] + [responses[6], AIMessage(content="Done")])
    result = run_planner_agent(request, model=model, trip_reader=reader, place_reader=places)
    assert result.status is PlannerOutcomeStatus.INCOMPLETE


def test_equal_numbers_with_different_currencies_do_not_prove_price():
    _, p, _, _, _, ws, _ = setup_case("valid")
    name = p.places["a"].name
    for host, currency in (("first", "USD"), ("second", "EUR")):
        text = f"{name} adult admission is 32 {currency} per person. {host} ticket office."
        hit = ws.evidence_store.register_web_hit(title=name, url=f"https://{host}.example/price",
            snippet=text, source_provider="search")
        ws.evidence_store.record_candidate_fact(subject_place_id="a", fact_type="price", value=32,
            source_evidence_id=hit.evidence_id, supporting_excerpt=text, currency=currency,
            unit="per_person", audience="adult", subject_entity_name=name, verified_entity_names=(name,))
    checks = completion.evaluate_requirements((GoalRequirement("fact", name, "price", 1, "adult"),), ws)
    assert checks[0].status is Status.INSUFFICIENT_DATA
