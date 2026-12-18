"""One-time Owner-authorized PA-05E.4.1 execution. No tools or provider fallback."""
import argparse
import json
from pathlib import Path
import subprocess
from time import monotonic

import httpx

from . import pa05e4_semantic_planning as sp

REPORTS = Path(__file__).resolve().parents[1] / "reports"
FROZEN = REPORTS / "pa05e4_isolated_semantic_planning_offline_v1/candidate_manifest.json"
OUTPUT = REPORTS / "pa05e41_semantic_probe_live_v1"
REVIEWED_HEAD = "4c6c1439041ca6ad842941fe97956241d6b5b742"


def write_json(path, value):
    with path.open("x", encoding="utf8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def verify():
    frozen = json.loads(FROZEN.read_text(encoding="utf8"))
    if frozen != sp.manifest():
        raise RuntimeError("frozen_manifest_mismatch")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if head != REVIEWED_HEAD:
        raise RuntimeError("reviewed_head_mismatch")
    if subprocess.run(["git", "diff", "--quiet", "HEAD", "--"]).returncode:
        raise RuntimeError("tracked_worktree_changed")
    if OUTPUT.exists():
        raise RuntimeError("output_already_exists")
    return frozen


class WireGate:
    """Enforce the frozen wire request and one HTTP request per reserved attempt."""
    def __init__(self, data):
        self.expected = sp.messages(data)
        self.total = 0
        self.current = 0

    def begin(self):
        self.current = 0

    def check(self, request):
        if request.method != "POST" or str(request.url) != sp.ENDPOINT + "/chat/completions":
            raise RuntimeError("unexpected_endpoint")
        body = json.loads(request.content)
        if (body.get("model") != sp.MODEL or body.get("temperature") != 0.2
            or body.get("max_tokens") != 2048 or body.get("thinking") != {"type": "disabled"}
            or body.get("response_format") != {"type": "json_object"} or "tools" in body
            or body.get("messages") != self.expected):
            raise RuntimeError("wire_configuration_mismatch")
        if self.current or self.total >= sp.ATTEMPTS:
            raise RuntimeError("unexpected_retry_or_budget")
        self.current += 1
        self.total += 1


class Capture:
    def __init__(self, adapter):
        self.adapter = adapter
        self.reply = None

    def invoke(self, messages):
        self.reply = self.adapter.invoke(messages)
        return self.reply


def execute(*, owner_authorized=False):
    if owner_authorized is not True:
        raise PermissionError("separate_owner_authorization_required")
    frozen = verify()
    # Credential loading is confined to the authorized execution path.
    from app.agents.base import provider_catalog
    config = provider_catalog()["deepseek"]
    if not config.api_key or config.base_url != sp.ENDPOINT:
        raise RuntimeError("credential_or_configuration_unavailable")
    # The provider's default model is not used. build_probe_adapter binds the
    # authorized model explicitly and WireGate verifies the actual request.
    guard = sp.ProtectedDataRegistry()
    guard.register([config.api_key])
    data = sp.frozen_input()
    guard.check_outbound_text(sp.PROMPT)
    sp.check_semantic_text(guard, data.model_dump_json(), data.dates)
    ledger = sp.ExclusiveAttemptLedger(OUTPUT)
    write_json(OUTPUT / "manifest.json", {**frozen, "state": "IN_PROGRESS", "authorization": "OWNER_AUTHORIZED",
        "live_started": True, "reviewed_head": REVIEWED_HEAD,
        "provider_default_model_matches": config.model == sp.MODEL})
    gate, rows = WireGate(data), []
    started = monotonic()
    try:
        with httpx.Client(event_hooks={"request": [gate.check]}, follow_redirects=False) as client:
            for attempt in range(sp.ATTEMPTS):
                gate.begin()
                capture = Capture(sp.build_probe_adapter(api_key=config.api_key, http_client=client))
                result = sp.run_attempt(capture, data, ledger, registry=guard)
                row = {**result, "http_requests": gate.current}
                reply = capture.reply
                if reply is not None:
                    usage = getattr(reply, "usage_metadata", None) or {}
                    row["usage"] = {k: v for k in ("input_tokens", "output_tokens", "total_tokens")
                                    if type(v := usage.get(k)) is int and 0 <= v <= 10000000}
                    model = (getattr(reply, "response_metadata", None) or {}).get("model_name")
                    row["reported_model_matches"] = model == sp.MODEL if model else None
                    if row["reported_model_matches"] is False or row["usage"].get("output_tokens", 0) > 2048:
                        ledger.stop()
                        row["integrity_stop"] = True
                    if result.get("schema_success") and result.get("failure") != "privacy_blocked":
                        # The same privacy guard already checked this content in run_attempt.
                        row["proposal"] = sp.Proposal.model_validate_json(reply.content).model_dump(mode="json")
                rows.append(row)
                write_json(OUTPUT / f"result-{attempt + 1}.json", row)
                if ledger.stopped:
                    break
    finally:
        write_json(OUTPUT / "summary.json", {"attempts_reserved": ledger.attempts,
            "model_http_requests": gate.total, "travel_provider_http": 0, "automatic_retries": 0,
            "stopped": ledger.stopped, "elapsed_seconds": round(monotonic() - started, 2),
            "results_written": len(rows), "full_l01_runs": 0})
    return {"attempts_reserved": ledger.attempts, "model_http_requests": gate.total,
            "results_written": len(rows), "stopped": ledger.stopped}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-authorized", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(execute(owner_authorized=args.owner_authorized)))
    except Exception as exc:
        # Exception messages can contain credentials or provider payloads.
        print(json.dumps({"failure_type": type(exc).__name__, "execution_stopped": True}))
        raise SystemExit(1) from None
