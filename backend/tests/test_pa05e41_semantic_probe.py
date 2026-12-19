import httpx
import pytest

from evals.planner import pa05e41_semantic_probe as probe
from evals.planner import pa05e4_semantic_planning as sp


def request(**overrides):
    body = {"model": sp.MODEL, "temperature": 0.2, "max_tokens": 2048,
            "thinking": {"type": "disabled"}, "response_format": {"type": "json_object"},
            "messages": sp.messages(sp.frozen_input())}
    body.update(overrides)
    return httpx.Request("POST", sp.ENDPOINT + "/chat/completions", json=body)


def test_no_authorization_no_execution():
    with pytest.raises(PermissionError):
        probe.execute()


def test_wire_gate_enforces_single_frozen_request_per_slot():
    gate = probe.WireGate(sp.frozen_input())
    gate.begin()
    gate.check(request())
    with pytest.raises(RuntimeError, match="retry_or_budget"):
        gate.check(request())
    gate.begin()
    gate.check(request())
    gate.begin()
    gate.check(request())
    gate.begin()
    with pytest.raises(RuntimeError, match="retry_or_budget"):
        gate.check(request())
    assert gate.total == 3


@pytest.mark.parametrize("change", [{"model": "other"}, {"tools": []}, {"max_tokens": 4096},
                                   {"messages": [{"role": "user", "content": "changed"}]}])
def test_wire_gate_rejects_changed_configuration(change):
    gate = probe.WireGate(sp.frozen_input())
    with pytest.raises(RuntimeError, match="configuration_mismatch"):
        gate.check(request(**change))
    assert gate.total == 0
