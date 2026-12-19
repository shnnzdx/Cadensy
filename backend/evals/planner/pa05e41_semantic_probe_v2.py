"""PA-05E.4.1 V2. Frozen request, exclusive run directory and no automatic retries."""
import argparse
import json
from pathlib import Path
import re
import subprocess
from time import monotonic

import httpx

from . import pa05e4_semantic_planning as sp
from . import pa05e41_flash_config as config

REPORTS = Path(__file__).resolve().parents[1] / "reports"
PREFLIGHT = REPORTS / "pa05e41_semantic_probe_v2_preflight/candidate_manifest.json"
OUTPUT = REPORTS / "pa05e41_semantic_probe_live_v2"
PARENT = "d66f78b686d2ba703656540ec92f1ab158ca95ab"
# The Owner supplied this deployed name for the canonical Flash endpoint.
EXPECTED_RESPONSES = {config.MODEL.casefold(), "deepseek-v4.1-flash-1214"}
MODEL_NAME = re.compile(r"[a-z][a-z0-9]{0,23}(?:[._-][a-z0-9]{1,24}){0,8}", re.IGNORECASE)


def manifest():
    previous = config.manifest()
    source = Path(__file__).read_text(encoding="utf8")
    return {**previous, "evaluation_version": "pa05e41-v2", "source_revision": PARENT,
        "source_revision_scope": "reviewed parent; runner fingerprint binds V2 changes",
        "runner_sha256": sp.digest(previous["runner_sha256"] + source),
        "proposed_run_directory": OUTPUT.name,
        "response_model_policy": "record safe wire names; stop on missing or unexpected identifier",
        "expected_response_names": sorted(EXPECTED_RESPONSES),
        "statistics": "V2 only; V1 is a separate historical sample"}


def verify_frozen():
    frozen = json.loads(PREFLIGHT.read_text(encoding="utf8"))
    if frozen != manifest():
        raise RuntimeError("frozen_manifest_mismatch")
    previous = json.loads((REPORTS / "pa05e4_isolated_semantic_planning_offline_v1/candidate_manifest.json")
                          .read_text(encoding="utf8"))
    for key in ("input_sha256", "prompt_sha256", "schema_sha256", "messages_sha256"):
        if frozen[key] != previous[key]:
            raise RuntimeError("semantic_contract_changed")
    return frozen


def safe_model_name(value, guard):
    if not isinstance(value, str) or len(value) > 80 or not MODEL_NAME.fullmatch(value):
        return None
    try:
        guard.check_outbound_text(value)
    except sp.SecurityBoundaryError:
        return None
    return value


class WireGate:
    def __init__(self, data, guard):
        self.expected = sp.messages(data)
        self.guard = guard
        self.total = 0
        self.current = 0
        self.requested_model = None
        self.response_model = None

    def begin(self):
        self.current = 0
        self.requested_model = self.response_model = None

    def request(self, request):
        if request.method != "POST" or str(request.url) != sp.ENDPOINT + "/chat/completions":
            raise RuntimeError("unexpected_endpoint")
        body = json.loads(request.content)
        if (body.get("model") != config.MODEL or body.get("temperature") != 0.2
            or body.get("max_tokens") != 2048 or body.get("thinking") != {"type": "disabled"}
            or body.get("response_format") != {"type": "json_object"} or "tools" in body
            or body.get("messages") != self.expected):
            raise RuntimeError("wire_configuration_mismatch")
        if self.current or self.total >= sp.ATTEMPTS:
            raise RuntimeError("unexpected_retry_or_budget")
        self.requested_model = safe_model_name(body["model"], self.guard)
        if self.requested_model != config.MODEL:
            raise RuntimeError("unsafe_requested_model")
        self.current += 1
        self.total += 1

    def response(self, response):
        if not 200 <= response.status_code < 300:
            return
        try:
            response.read()
            body = response.json()
            self.response_model = safe_model_name(body.get("model"), self.guard) if isinstance(body, dict) else None
        except (ValueError, TypeError):
            self.response_model = None


class Capture:
    def __init__(self, adapter):
        self.adapter = adapter
        self.reply = None

    def invoke(self, messages):
        self.reply = self.adapter.invoke(messages)
        return self.reply


def write_json(path, value):
    with path.open("x", encoding="utf8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _run(frozen, output, api_key, transport=None):
    """Shared execution path for live requests and MockTransport preflight."""
    guard = sp.ProtectedDataRegistry()
    guard.register([api_key])
    data = sp.frozen_input()
    guard.check_outbound_text(sp.PROMPT)
    sp.check_semantic_text(guard, data.model_dump_json(), data.dates)
    ledger = sp.ExclusiveAttemptLedger(output)
    mode = "MOCK_PREFLIGHT" if transport is not None else "OWNER_AUTHORIZED"
    write_json(output / "manifest.json", {**frozen, "state": "IN_PROGRESS", "authorization": mode,
        "live_started": transport is None})
    gate, rows, started = WireGate(data, guard), [], monotonic()
    try:
        with httpx.Client(transport=transport, event_hooks={"request": [gate.request], "response": [gate.response]},
                          follow_redirects=False) as client:
            for index in range(sp.ATTEMPTS):
                gate.begin()
                capture = Capture(config.build_adapter(api_key=api_key, http_client=client))
                result = sp.run_attempt(capture, data, ledger, registry=guard)
                row = {**result, "http_requests": gate.current, "requested_model": gate.requested_model,
                       "response_model": gate.response_model}
                if result.get("response_received"):
                    name = gate.response_model
                    status = ("exact" if name == config.MODEL else
                              "owner_declared_alias" if name and name.casefold() in EXPECTED_RESPONSES else
                              "unexpected" if name else "unavailable")
                    row["model_identity_status"] = status
                    if status in {"unexpected", "unavailable"}:
                        ledger.stop()
                        row["integrity_stop"] = True
                reply = capture.reply
                if reply is not None:
                    usage = getattr(reply, "usage_metadata", None) or {}
                    row["usage"] = {k: v for k in ("input_tokens", "output_tokens", "total_tokens")
                                    if type(v := usage.get(k)) is int and 0 <= v <= 10000000}
                    if row["usage"].get("output_tokens", 0) > 2048:
                        ledger.stop()
                        row["integrity_stop"] = True
                    if result.get("schema_success") and result.get("failure") != "privacy_blocked":
                        row["proposal"] = sp.Proposal.model_validate_json(reply.content).model_dump(mode="json")
                rows.append(row)
                write_json(output / f"result-{index + 1}.json", row)
                if ledger.stopped:
                    break
    finally:
        write_json(output / "summary.json", {"attempts_reserved": ledger.attempts, "model_http_requests": gate.total,
            "travel_provider_http": 0, "automatic_retries": 0, "full_l01_runs": 0,
            "stopped": ledger.stopped, "elapsed_seconds": round(monotonic() - started, 2),
            "results_written": len(rows), "statistics_scope": "V2 only", "v1_included": False})
    return rows


def execute(*, owner_authorized=False, reviewed_head=None):
    if owner_authorized is not True or not reviewed_head:
        raise PermissionError("separate_owner_authorization_and_reviewed_head_required")
    frozen = verify_frozen()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if head != reviewed_head or subprocess.run(["git", "diff", "--quiet", "HEAD", "--"]).returncode:
        raise RuntimeError("reviewed_worktree_mismatch")
    if OUTPUT.exists():
        raise FileExistsError("output_already_exists")
    from app.agents.base import provider_catalog
    provider = provider_catalog()["deepseek"]
    if not provider.api_key or provider.base_url != sp.ENDPOINT or provider.model != config.MODEL:
        raise RuntimeError("credential_or_configuration_unavailable")
    rows = _run(frozen, OUTPUT, provider.api_key)
    return {"results_written": len(rows), "output": OUTPUT.name}


def preflight():
    """Run the same execution path through MockTransport only."""
    import tempfile
    from .pa05e21_graph import network_fence
    from .pa05e4_preflight import synthetic_proposal
    frozen = verify_frozen()
    calls = []
    def respond(request):
        body = json.loads(request.content)
        calls.append(body["model"])
        name = config.MODEL if len(calls) != 2 else "DeepSeek-V4.1-Flash-1214"
        return httpx.Response(200, json={"id": "offline", "object": "chat.completion", "created": 0,
            "model": name, "choices": [{"index": 0, "message": {"role": "assistant",
            "content": json.dumps(synthetic_proposal(sp.frozen_input()))}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
    with network_fence() as blocked, tempfile.TemporaryDirectory() as tmp:
        rows = _run(frozen, Path(tmp) / "mock-run", "offline-placeholder", httpx.MockTransport(respond))
    assert not blocked and len(calls) == 3 and all(r["scheduling_ready"] for r in rows)
    assert rows[1]["model_identity_status"] == "owner_declared_alias"
    return {"mock_requests": len(calls), "external_connection_attempts": len(blocked),
            "requested_models": [r["requested_model"] for r in rows],
            "response_models": [r["response_model"] for r in rows],
            "identity_statuses": [r["model_identity_status"] for r in rows],
            "scheduling_ready": sum(r["scheduling_ready"] for r in rows), "v1_included": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--write-manifest", action="store_true")
    mode.add_argument("--owner-authorized", action="store_true")
    parser.add_argument("--reviewed-head")
    args = parser.parse_args()
    try:
        if args.write_manifest:
            PREFLIGHT.parent.mkdir(parents=True, exist_ok=True)
            with PREFLIGHT.open("x", encoding="utf8") as f:
                json.dump(manifest(), f, indent=2)
                f.write("\n")
            print(json.dumps({"manifest_written": True, "live_started": False}))
        else:
            print(json.dumps(preflight() if args.preflight else
                             execute(owner_authorized=args.owner_authorized, reviewed_head=args.reviewed_head)))
    except Exception as exc:
        print(json.dumps({"failure_type": type(exc).__name__, "execution_stopped": True}))
        raise SystemExit(1) from None
