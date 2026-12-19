import json

import httpx

from evals.planner import pa05e41_flash_config as config
from evals.planner import pa05e4_semantic_planning as frozen
from evals.planner.pa05e21_graph import network_fence


def test_canonical_candidate_and_mock_wire():
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "offline", "object": "chat.completion", "created": 0,
            "model": config.MODEL, "choices": [{"index": 0, "message": {"role": "assistant",
            "content": "{}"}, "finish_reason": "stop"}]})

    with network_fence() as blocked, httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = frozen.run_attempt(config.build_adapter(api_key="offline-placeholder", http_client=client),
                                    frozen.frozen_input(), frozen.AttemptLedger())
    assert not blocked and len(calls) == 1
    assert calls[0]["model"] == "deepseek-flash" and calls[0]["max_tokens"] == 2048
    assert calls[0]["thinking"] == {"type": "disabled"} and "tools" not in calls[0]
    assert result["failure"] == "schema_invalid"
    candidate = config.manifest()
    assert candidate["model"] == candidate["resolved_model_configuration"]["requested_model"] == "deepseek-flash"
    assert candidate["state"] == "PREFLIGHT_ONLY" and candidate["authorization"] == "NOT_AUTHORIZED"
    assert not candidate["live_started"]
