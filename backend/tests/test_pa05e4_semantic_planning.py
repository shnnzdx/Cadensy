import json
import socket
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from app.agents.planner_agent.security import ProtectedDataRegistry
from evals.planner import pa05e4_semantic_planning as sp
from evals.planner.pa05e21_graph import network_fence


def proposal(data=None):
    data = data or sp.frozen_input()
    return {"activity_intents": [
        {"place_id": p.id, "disposition": "scheduled", "proposed_date": str(data.dates[i % len(data.dates)]),
         "purpose": "Explore the requested experience", "priority": 2,
         "duration": {"disposition": "estimated", "minutes": 90, "uncertainty": "medium",
                      "source": "planning_estimate"}}
        for i, p in enumerate(data.required_places)]}


def assess(obj, data=None):
    return sp.parse_response(json.dumps(obj), data or sp.frozen_input())


def test_complete_proposal_and_existing_optimizer():
    result = assess(proposal())
    assert result["parse_success"] and result["schema_success"] and result["semantic_success"]
    assert result["scheduling_ready"]
    assert result["scheduling"]["attempted"] and result["scheduling"]["provisional_draft"]
    assert not result["scheduling"]["full_completion"]
    assert result["quality"]["natural_language_review"] == "required"


@pytest.mark.parametrize(("mutation", "failure"), [
    ("no_intents", "schema_invalid"), ("no_date", "schema_invalid"),
    ("null_date", "invalid_date"), ("no_duration", "schema_invalid"),
    ("extra_place", "unauthorized_place"), ("invented_id", "unauthorized_place"),
    ("verified", "unsupported_verified_duration"), ("no_uncertainty", "invalid_estimate"),
    ("bad_minutes", "schema_invalid"), ("bad_date", "invalid_date"),
    ("change_constraint", "schema_invalid"), ("missing_place", "missing_required_place"),
    ("duplicate", "duplicate_place"), ("bad_enum", "schema_invalid"),
    ("bad_window", "invalid_soft_window"), ("unknown_evidence", "unexpected_place_evidence"),
])
def test_adversarial_contract(mutation, failure):
    obj = proposal()
    a = obj["activity_intents"][0]
    if mutation == "no_intents": del obj["activity_intents"]
    elif mutation == "no_date": del a["proposed_date"]
    elif mutation == "null_date": a["proposed_date"] = None
    elif mutation == "no_duration": del a["duration"]
    elif mutation == "extra_place": obj["activity_intents"].append({**a, "place_id": "other"})
    elif mutation == "invented_id": a["place_id"] = "fake-id"
    elif mutation == "verified": a["duration"].update(disposition="verified", source="verified_fact", evidence_id="invented")
    elif mutation == "no_uncertainty": a["duration"]["uncertainty"] = None
    elif mutation == "bad_minutes": a["duration"]["minutes"] = -1
    elif mutation == "bad_date": a["proposed_date"] = "2028-01-01"
    elif mutation == "change_constraint": obj["budget"] = 999
    elif mutation == "missing_place": obj["activity_intents"].pop()
    elif mutation == "duplicate": obj["activity_intents"].append(a.copy())
    elif mutation == "bad_enum": a["duration"]["disposition"] = "certain"
    elif mutation == "bad_window": a["soft_window"] = {"start": 15, "end": 10}
    elif mutation == "unknown_evidence": a["evidence_id"] = "made-up"
    result = assess(obj)
    assert result.get("failure") == failure or failure in result.get("quality", {}).get("errors", [])
    assert not result["scheduling_ready"]


def test_insufficient_basis_is_valid_but_not_ready():
    obj = proposal()
    obj["activity_intents"][0]["duration"] = {"disposition": "insufficient_basis", "minutes": None,
        "uncertainty": None, "source": None, "missing_information": "Visit scope"}
    result = assess(obj)
    assert result["semantic_success"] and not result["scheduling_ready"]
    assert not result["scheduling"]["attempted"]
    obj["activity_intents"][0]["duration"]["missing_information"] = None
    assert "invalid_unknown_duration" in assess(obj)["quality"]["errors"]


def test_unresolved_disposition_and_date_coverage():
    obj = proposal()
    a = obj["activity_intents"][0]
    a.update(disposition="requires_user_decision", proposed_date=None, reason="Confirm visit scope")
    result = assess(obj)
    assert result["semantic_success"] and not result["scheduling_ready"]
    assert "date_coverage_missing" in result["quality"]["pending"]


@pytest.mark.parametrize("content", ['{', '{"activity_intents":', '{"x":1,"x":2}', '{"x":NaN}', 'not json'])
def test_invalid_json_and_truncation(content):
    assert sp.parse_response(content, sp.frozen_input())["failure"] == "invalid_json"


def test_verified_evidence_and_hard_conflicts():
    raw = sp.frozen_input().model_dump()
    raw["known_facts"] = [{"id": "duration-1", "place_id": "fixture:place-1", "kind": "duration", "value": 90}]
    data = sp.SemanticInput.model_validate(raw)
    obj = proposal(data)
    obj["activity_intents"][0]["duration"].update(disposition="verified", source="verified_fact", evidence_id="duration-1")
    assert assess(obj, data)["semantic_success"]
    obj["activity_intents"][0]["duration"]["minutes"] = 100
    assert "unsupported_verified_duration" in assess(obj, data)["quality"]["errors"]
    raw["known_facts"] = [{"id": "price-1", "place_id": "fixture:place-1", "kind": "price",
                            "value": 200, "currency": "USD", "unit": "per_person"}]
    data = sp.SemanticInput.model_validate(raw)
    assert "known_budget_conflict" in assess(proposal(data), data)["quality"]["errors"]
    raw["known_facts"][0]["currency"] = "EUR"
    data = sp.SemanticInput.model_validate(raw)
    assert assess(proposal(data), data)["semantic_success"]


def test_non_chicago_independent_input_and_constraints():
    raw = sp.frozen_input().model_dump()
    raw.update(destination="Lisbon", required_places=({"id": "fixture:a", "name": "Museum", "identity_basis": "synthetic_fixture"},),
               hard_constraints=({"kind": "time_window", "earliest": 9, "latest": 12},), require_each_date=False)
    data = sp.SemanticInput.model_validate(raw)
    obj = proposal(data)
    obj["activity_intents"][0]["soft_window"] = {"start": 13, "end": 14}
    assert "hard_window_conflict" in assess(obj, data)["quality"]["errors"]
    obj["activity_intents"][0]["soft_window"] = {"start": 10, "end": 11}
    assert assess(obj, data)["scheduling_ready"]
    raw["dates"] = ()
    with pytest.raises(ValidationError): sp.SemanticInput.model_validate(raw)


def test_protected_commitment_and_capacity_are_preserved():
    raw = sp.frozen_input().model_dump()
    raw["hard_constraints"] = ({"kind": "time_window", "earliest": 9, "latest": 11},)
    raw["protected_commitments"] = ({"id": "anchor", "date": raw["dates"][0], "start_hour": 9,
                                    "duration_min": 90, "protection": "booked"},)
    data = sp.SemanticInput.model_validate(raw)
    assert "day_capacity_conflict" in assess(proposal(data), data)["quality"]["errors"]
    raw["protected_commitments"][0]["duration_min"] = None
    data = sp.SemanticInput.model_validate(raw)
    assert "protected_commitment_timing_unknown" in assess(proposal(data), data)["quality"]["pending"]


def test_evidence_projection_drops_unknown_values():
    from evals.planner.pa05e4_live_evidence import safe_code
    assert safe_code("private-sentinel") == "unknown"
    assert safe_code("search_web", {"search_web"}) == "search_web"


class Fake:
    def __init__(self, reply=None, exc=None):
        self.calls, self.reply, self.exc = 0, reply, exc

    def invoke(self, messages):
        self.calls += 1
        if self.exc: raise self.exc
        return self.reply


def test_timeout_consumes_attempt_and_no_retry(tmp_path):
    ledger = sp.ExclusiveAttemptLedger(tmp_path / "run")
    fake = Fake(exc=TimeoutError())
    for n in range(1, 4):
        result = sp.run_attempt(fake, sp.frozen_input(), ledger)
        assert result["attempt"] == n and result["failure"] == "timeout"
    with pytest.raises(RuntimeError): sp.run_attempt(fake, sp.frozen_input(), ledger)
    assert fake.calls == 3 and len(list((tmp_path / "run").glob("attempt-*.json"))) == 3
    with pytest.raises(FileExistsError): sp.ExclusiveAttemptLedger(tmp_path / "run")


def test_privacy_stop():
    registry = ProtectedDataRegistry()
    registry.register(["private-sentinel"])
    raw = sp.frozen_input().model_dump()
    raw["goal"] = "private-sentinel"
    fake = Fake()
    ledger = sp.AttemptLedger()
    assert sp.run_attempt(fake, sp.SemanticInput.model_validate(raw), ledger, registry=registry)["failure"] == "privacy_blocked"
    assert ledger.stopped and fake.calls == 0
    ledger = sp.AttemptLedger()
    reply = SimpleNamespace(content="private-sentinel", additional_kwargs={})
    assert sp.run_attempt(Fake(reply), sp.frozen_input(), ledger, registry=registry)["failure"] == "privacy_blocked"
    assert ledger.stopped


def test_configuration_error_stops_and_does_not_retry():
    ledger, fake = sp.AttemptLedger(), Fake(exc=ValueError("offline configuration error"))
    assert sp.run_attempt(fake, sp.frozen_input(), ledger)["failure"] == "transport_or_configuration_error"
    with pytest.raises(RuntimeError):
        sp.run_attempt(fake, sp.frozen_input(), ledger)
    assert fake.calls == 1


def test_refusal_and_unexpected_tool():
    reply = SimpleNamespace(content="{", response_metadata={"finish_reason": "length"})
    assert sp.run_attempt(Fake(reply), sp.frozen_input(), sp.AttemptLedger())["failure"] == "truncated_response"
    reply = SimpleNamespace(content="", additional_kwargs={"refusal": "declined"})
    assert sp.run_attempt(Fake(reply), sp.frozen_input(), sp.AttemptLedger())["failure"] == "refusal"
    reply = SimpleNamespace(content="", tool_calls=[{"name": "unexpected"}])
    ledger = sp.AttemptLedger()
    assert sp.run_attempt(Fake(reply), sp.frozen_input(), ledger)["failure"] == "unexpected_tool_call"
    assert ledger.stopped


def test_network_fence_blocks_external():
    with network_fence() as blocked:
        with pytest.raises(AssertionError):
            socket.getaddrinfo("example.invalid", 443)
    assert blocked == ["blocked"]


def test_existing_adapter_wire_format_and_no_retries():
    calls = []
    def respond(request):
        calls.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"id": "offline", "object": "chat.completion", "created": 0,
            "model": sp.MODEL, "choices": [{"index": 0, "message": {"role": "assistant",
            "content": json.dumps(proposal())}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
    with network_fence() as blocked, httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = sp.build_probe_adapter(api_key="offline-placeholder", http_client=client)
        result = sp.run_attempt(adapter, sp.frozen_input(), sp.AttemptLedger())
    assert not blocked and len(calls) == 1 and result["scheduling_ready"]
    url, body = calls[0]
    assert url == sp.ENDPOINT + "/chat/completions"
    assert body["model"] == sp.MODEL and body["temperature"] == 0.2
    assert body["max_tokens"] == 2048 and body["thinking"] == {"type": "disabled"}
    assert body["response_format"] == {"type": "json_object"} and "tools" not in body


def test_sdk_timeout_is_not_retried():
    calls = []
    def timeout(request):
        calls.append(1)
        raise httpx.ReadTimeout("offline timeout", request=request)
    with network_fence() as blocked, httpx.Client(transport=httpx.MockTransport(timeout)) as client:
        result = sp.run_attempt(sp.build_probe_adapter(api_key="offline-placeholder", http_client=client),
                                sp.frozen_input(), sp.AttemptLedger())
    assert result["failure"] == "timeout" and len(calls) == 1 and not blocked


def test_manifest_preflight_only():
    m = sp.manifest()
    assert (m["state"], m["authorization"], m["live_started"]) == ("PREFLIGHT_ONLY", "NOT_AUTHORIZED", False)
    assert m["attempt_ceiling"] == 3 and m["retries"] == 0 and not m["failover"]
    assert len(m["input_sha256"]) == len(m["runner_sha256"]) == 64
