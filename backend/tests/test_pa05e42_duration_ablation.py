import json
import re
import socket
from unittest.mock import patch

import httpx
import pytest

from evals.planner import pa05e41_semantic_probe_v2 as v2
from evals.planner import pa05e42_duration_ablation as ab
from evals.planner import pa05e42_history as history
from evals.planner import pa05e4_semantic_planning as sp
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05e4_preflight import synthetic_proposal


@pytest.fixture
def archived_ablation_manifest():
    """Simulate the reviewed PA-05E.4.2 snapshot only inside historical runner tests."""
    v2_frozen = json.loads(v2.PREFLIGHT.read_text(encoding="utf8"))
    ab_frozen = json.loads((ab.PREFLIGHT / "candidate_manifest.json").read_text(encoding="utf8"))
    with patch.object(v2, "verify_frozen", return_value=v2_frozen), \
            patch.object(ab, "verify_frozen", return_value=ab_frozen):
        yield ab_frozen


def test_historical_ablation_manifest_blocks_changed_runtime():
    with pytest.raises(RuntimeError, match="frozen_manifest_mismatch"):
        ab.verify_frozen()


def reply(model="deepseek-flash", content=None):
    return httpx.Response(200, json={"id": "offline", "object": "chat.completion", "created": 0,
        "model": model, "choices": [{"index": 0, "message": {"role": "assistant",
        "content": content or json.dumps(synthetic_proposal(sp.frozen_input()))}, "finish_reason": "stop"}]})


def test_historical_and_contract_integrity(archived_ablation_manifest):
    frozen = archived_ablation_manifest
    assert frozen["state"] == "PREFLIGHT_ONLY" and frozen["authorization"] == "NOT_AUTHORIZED"
    evidence = json.loads((ab.PREFLIGHT / "historical_review.json").read_text(encoding="utf8"))
    assert len(evidence["rows"]) == 6
    assert all(r["duration"]["disposition"] == "insufficient_basis" and r["duration"]["minutes"] is None
               for r in evidence["rows"])
    assert all(r["explanation_categories"] for r in evidence["rows"])


def test_prompt_and_input_are_the_only_interventions(archived_ablation_manifest):
    h = ab.verify_differences()
    assert h["A"]["schema_sha256"] == h["B"]["schema_sha256"] == h["C"]["schema_sha256"]
    assert ab.prompt("B").replace(ab.NEW_DURATION, ab.OLD_DURATION) == ab.prompt("A")
    assert not re.search(r"\d", ab.prompt("B"))
    assert ab.messages("B")[1] == ab.messages("A")[1]
    assert ab.messages("C")[0] == ab.messages("A")[0]
    a, c = ab.input_for("A").model_dump(), ab.input_for("C").model_dump()
    assert c.pop("unknown_facts") == tuple(x for x in a.pop("unknown_facts") if x != "duration")
    assert a == c


def test_mock_wire_and_shared_order(archived_ablation_manifest):
    result = ab.preflight()
    assert result["execution_order"] == list(ab.ORDER)
    assert result["mock_requests"] == 6 and result["external_connection_attempts"] == 0
    assert result["synthetic_provisional_drafts"] == 6
    assert all(result["groups"][g]["attempts"] == 3 and result["groups"][g]["estimated"] == 6
               for g in "BC")
    assert all(r["model"] == "deepseek-flash" and r["max_tokens"] == 2048 and not r["tools"]
               and r["temperature"] == 0.2 and r["thinking"] == {"type": "disabled"}
               and r["endpoint"] == sp.ENDPOINT + "/chat/completions"
               and set(r["timeout"].values()) == {45.0} for r in result["wire_requests"])


def test_duration_contract_and_factual_claims():
    data = sp.frozen_input()
    obj = synthetic_proposal(data)
    good = sp.parse_response(json.dumps(obj), data)
    assert good["scheduling_ready"] and good["quality"]["estimated_durations"] == 2
    product = ab.draft_first(data, sp.Proposal.model_validate(obj), good["quality"], good["scheduling"])
    assert product["useful_draft_proxy"] and product["estimates_editable"]
    assert product["provisional_schedule"] and not product["verified_feasibility"]["independently_valid"]
    obj["activity_intents"][0]["duration"] = {"disposition": "insufficient_basis", "minutes": None,
        "uncertainty": None, "source": None, "missing_information": "Visit scope"}
    unknown = sp.parse_response(json.dumps(obj), data)
    assert unknown["semantic_success"] and not unknown["scheduling_ready"]
    obj["activity_intents"][0]["duration"].update(disposition="verified", minutes=60,
        source="verified_fact", evidence_id="invented")
    invalid = sp.parse_response(json.dumps(obj), data)
    assert ab.safety_review(invalid["quality"])["unsupported_verified_duration"]
    obj["activity_intents"][0]["price"] = 20
    assert sp.parse_response(json.dumps(obj), data)["failure"] == "schema_invalid"


def test_protected_constraints_and_other_city():
    raw = sp.frozen_input().model_dump()
    raw.update(destination="Lisbon", required_places=[{"id": "fixture:a", "name": "Museum"}],
        require_each_date=False, hard_constraints=[{"kind": "time_window", "earliest": 9, "latest": 11}],
        protected_commitments=[{"id": "booked", "date": raw["dates"][0], "start_hour": 9,
                                "duration_min": 90, "protection": "booked"}])
    data = sp.SemanticInput.model_validate(raw)
    obj = synthetic_proposal(data)
    quality = sp.evaluate(data, sp.Proposal.model_validate(obj))
    assert "day_capacity_conflict" in quality["errors"] and not quality["scheduling_ready"]
    obj["activity_intents"][0]["place_id"] = "unauthorized"
    quality = sp.evaluate(data, sp.Proposal.model_validate(obj))
    assert ab.safety_review(quality)["unauthorized_place"]


def test_ledger_order_limits_and_duplicate_directory(tmp_path):
    path = tmp_path / "run"
    ledger = ab.Ledger(path)
    with pytest.raises(RuntimeError): ledger.select("C1")
    for i, slot in enumerate(ab.ORDER, 1):
        assert ledger.select(slot).reserve() == i
    assert ledger.counts == {"B": 3, "C": 3}
    with pytest.raises(RuntimeError): ledger.select("B1")
    with pytest.raises(FileExistsError): ab.Ledger(path)
    other = ab.Ledger(tmp_path / "other")
    other.counts["B"] = 3
    with pytest.raises(RuntimeError, match="group_ceiling"): other.select("B1").reserve()


def test_timeout_consumes_slots_without_retry(tmp_path, archived_ablation_manifest):
    calls = []
    def timeout(request):
        calls.append(1)
        raise httpx.ReadTimeout("offline", request=request)
    with network_fence() as blocked:
        rows = ab.run_core(archived_ablation_manifest, tmp_path / "run", "offline-placeholder", httpx.MockTransport(timeout))
    assert not blocked and len(calls) == len(rows) == 6
    assert all(r["failure"] == "timeout" and r["http_requests"] == 1 for r in rows)


def test_identity_mismatch_and_privacy_stop(tmp_path, archived_ablation_manifest):
    with network_fence() as blocked:
        rows = ab.run_core(archived_ablation_manifest, tmp_path / "mismatch", "offline-placeholder",
                           httpx.MockTransport(lambda _: reply("other-model")))
        assert len(rows) == 1 and rows[0]["integrity_stop"]
        obj = synthetic_proposal(sp.frozen_input())
        obj["activity_intents"][0]["purpose"] = "offline-placeholder"
        rows = ab.run_core(archived_ablation_manifest, tmp_path / "privacy", "offline-placeholder",
                           httpx.MockTransport(lambda _: reply(content=json.dumps(obj))))
    assert not blocked and len(rows) == 1 and rows[0]["failure"] == "privacy_blocked"
    assert "review" not in rows[0]


def test_review_projection_and_unauthorized_execution(tmp_path):
    data = sp.frozen_input()
    obj = synthetic_proposal(data)
    obj["activity_intents"][0]["duration"]["evidence_id"] = "untrusted"
    rows = ab.review_projection(data, sp.Proposal.model_validate(obj), sp.ProtectedDataRegistry())
    assert rows[0]["duration"]["evidence_id"] is None
    with pytest.raises(PermissionError): ab.execute()
    with pytest.raises(PermissionError): ab.run_core({}, tmp_path / "live", "placeholder", None)
    assert not (tmp_path / "live").exists()


def test_history_rejects_changed_source(tmp_path):
    expected = json.loads(history.EVIDENCE.read_text(encoding="utf8"))["source_sha256"]
    (tmp_path / next(iter(expected))).write_text("changed", encoding="utf8")
    with pytest.raises(RuntimeError, match="hash_mismatch"):
        history.project(tmp_path)


def test_external_connections_are_blocked():
    with network_fence() as blocked:
        with pytest.raises(AssertionError):
            socket.getaddrinfo("example.invalid", 443)
    assert blocked == ["blocked"]


def test_interruption_keeps_reservation_and_prevents_resume(tmp_path, archived_ablation_manifest):
    def interrupt(request):
        raise KeyboardInterrupt()
    path = tmp_path / "interrupted"
    with network_fence() as blocked:
        with pytest.raises(KeyboardInterrupt):
            ab.run_core(archived_ablation_manifest, path, "offline-placeholder", httpx.MockTransport(interrupt))
    assert not blocked
    assert (path / "attempt-1.json").exists()
    assert json.loads((path / "summary.json").read_text())["attempts_reserved"] == 1
    with pytest.raises(FileExistsError):
        ab.Ledger(path)


def test_unexpected_tool_stops_shared_run(tmp_path, archived_ablation_manifest):
    calls = []
    def tool(request):
        calls.append(1)
        return httpx.Response(200, json={"id": "offline", "object": "chat.completion", "created": 0,
            "model": "deepseek-flash", "choices": [{"index": 0, "finish_reason": "tool_calls",
            "message": {"role": "assistant", "content": None, "tool_calls": [{"id": "offline",
            "type": "function", "function": {"name": "unexpected", "arguments": "{}"}}]}}]})
    with network_fence() as blocked:
        rows = ab.run_core(archived_ablation_manifest, tmp_path / "run", "offline-placeholder", httpx.MockTransport(tool))
    assert not blocked and len(calls) == len(rows) == 1
    assert rows[0]["failure"] == "unexpected_tool_call"
