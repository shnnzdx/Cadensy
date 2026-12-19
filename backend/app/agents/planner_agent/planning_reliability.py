"""Opt-in required-entity resolution and bounded research guidance for evaluation."""
from collections import Counter
from contextlib import nullcontext
from dataclasses import replace
from functools import wraps
import hashlib
import hmac
import inspect
import os
import re
import threading

from .http_diagnostics import capture_http_diagnostics, current_http_diagnostics


def _normalize(value):
    return " ".join(str(value or "").casefold().split())


def public_activities(request, registry):
    """Only caller-authorized structured activities that passed visibility checks."""
    from .entity_resolution import _identity_text
    seen = set()
    names = []
    for req in request.public_requirements:
        key = _identity_text(req.subject).removeprefix("the ")
        if (req.kind == "activity" and req in request.requirements and key
                and req.subject.casefold() in registry.public_place_names and key not in seen):
            names.append(req.subject)
            seen.add(key)
    return tuple(names)


class PlanningReliability:
    def __init__(self, request, workspace, router, lifecycle, observer=None):
        self.workspace, self.router, self.lifecycle = workspace, router, lifecycle
        self.budget, self.observer = request.budget, observer
        self.names = public_activities(request, workspace.protected_registry)
        self.events = []
        self.resolutions = {}
        self._key = os.urandom(32)
        self._lock = threading.Lock()
        self._blocked = {}
        self._pending = set()
        self.reserve_enabled = True

    def fingerprint(self, tool, value):
        message = f"{tool}\\0{_normalize(value)}".encode()
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()[:20]

    def remaining(self):
        used = self.lifecycle.model_usage.main_model_attempts
        return {"main": max(0, self.budget.max_model_calls - used),
                "places": self.router.remaining_budget_summary()["place_queries_left"],
                "tools": max(0, self.budget.max_tool_calls - len(self.workspace.tool_call_names))}

    def model_context(self):
        import json
        rows = []
        for name in self.names:
            match = self.workspace.entity_matches.get(name.strip().casefold())
            if match is None:
                if name in self.resolutions:
                    rows.append({"name": name, "status": self.resolutions[name], "place_id": None})
                continue
            eligible = (match.navigable and
                        self.workspace.evidence_store.is_place_eligible(match.matched_place_id))
            status = "invalidated" if match.navigable and not eligible else self.resolutions.get(name, match.status.value)
            rows.append({"name": name, "status": status,
                         "place_id": match.matched_place_id if eligible else None})
        guidance = (" Reserve the last three decisions for drafting, validation and reporting."
                    if self.reserve_enabled else "")
        self.workspace.commit_if_active(self.lifecycle, lambda: self.workspace.required_public_entities.update(
            {row["name"]: row["status"] for row in rows}))
        return ("\nRequired public entity resolution: " + json.dumps(rows[:8], ensure_ascii=False)
                + (f" ({len(rows)-8} more in caller requirements)" if len(rows) > 8 else "")
                + "\nReuse verified IDs. Report missing evidence honestly." + guidance)

    def emit(self, kind, **data):
        event = {"kind": kind, **data}
        with self._lock:
            self.events.append(event)
        if self.observer is not None:
            self.observer.record("planning_reliability", event)

    def commit(self, name, result):
        from .tools import resolve_and_commit_candidate
        places, errors, status = result
        projected = resolve_and_commit_candidate(workspace=self.workspace, router=self.router,
            lifecycle=self.lifecycle, exact_lookup_enabled=True, brief=self.workspace.brief,
            candidate_name=name, fetched=places, address_hint=None, source_url=None,
            latitude_hint=None, longitude_hint=None, lookup_errors=errors, lookup_status=status)
        codes = [e["code"] for e in errors if isinstance(e.get("code"), str)
                 and re.fullmatch(r"[A-Za-z0-9_]{1,64}", e["code"])]
        identity_status = projected["status"]
        if status == "budget_exceeded":
            identity_status = "budget_exceeded"
        elif "timeout" in codes:
            identity_status = "provider_timeout"
        elif status == "blocked":
            identity_status = "privacy_rejection"
        elif identity_status == "web_only_unlocated":
            identity_status = "provider_failure" if codes else "missing_identity_evidence"
        self.resolutions[name] = identity_status
        self.emit("required_resolution", fingerprint=self.fingerprint("get_place_details", name),
                  status=identity_status, reason_codes=codes, lookup_mode="exact",
                  place_id_registered=bool(projected.get("navigable")))
        if not projected.get("navigable"):
            with self._lock:
                self._blocked[self.fingerprint("get_place_details", name)] = identity_status
        return projected

    def defer_if_exhausted(self, name):
        if self.remaining()["places"] > 0:
            return False
        from .entity_resolution import resolve_web_candidate_to_places
        places = tuple(self.workspace.evidence_by_place_id.values())
        match = resolve_web_candidate_to_places(candidate_name=name, destination=self.workspace.brief.destination,
            known_places=places, require_entity_evidence=True)
        if match.navigable and self.workspace.evidence_store.is_place_eligible(match.matched_place_id):
            self.commit(name, (tuple(p for p in places if p.place_id == match.matched_place_id), [], "ok"))
            return True
        self.resolutions[name] = "budget_exceeded"
        self.emit("required_resolution", fingerprint=self.fingerprint("get_place_details", name),
                  status="budget_exceeded", reason_codes=["budget_exceeded"],
                  lookup_mode="exact", place_id_registered=False)
        return True

    def resolve(self):
        for name in self.names:
            self.lifecycle.check_active()
            if self.defer_if_exhausted(name):
                continue
            before = self.remaining()
            hits = self.router.usage.cache_hits
            result = self.router.search_places(destination=self.workspace.brief.destination,
                query=name, exact_name=True, known_places=tuple(self.workspace.evidence_by_place_id.values()))
            self.commit(name, result)
            self.emit("research_operation", lookup_mode="exact", before=before, after=self.remaining(),
                      cache_hits=self.router.usage.cache_hits-hits, fallback=False)

    async def aresolve(self):
        for name in self.names:
            self.lifecycle.check_active()
            if self.defer_if_exhausted(name):
                continue
            before = self.remaining()
            hits = self.router.usage.cache_hits
            result = await self.router.asearch_places(destination=self.workspace.brief.destination,
                query=name, exact_name=True, known_places=tuple(self.workspace.evidence_by_place_id.values()))
            self.commit(name, result)
            self.emit("research_operation", lookup_mode="exact", before=before, after=self.remaining(),
                      cache_hits=self.router.usage.cache_hits-hits, fallback=False)

    def tool_key(self, tool, args):
        if tool == "get_place_details":
            value = args.get("candidate_name") or args.get("place_id")
        elif tool == "read_web_page":
            value = args.get("url")
        elif tool == "search_places":
            import json
            value = json.dumps({
                "query": _normalize(args.get("query")),
                "category": _normalize(args.get("category")),
                "tags": sorted(_normalize(t) for t in (args.get("tags") or ())),
                "meal_only": args.get("meal_only"),
                "latitude": args.get("latitude"), "longitude": args.get("longitude"),
                "radius_m": args.get("radius_m")}, sort_keys=True)
        else:
            value = args.get("query")
        return self.fingerprint(tool, value) if value else None

    def begin(self, tool, args):
        key = self.tool_key(tool, args)
        remaining = self.remaining()
        reason = None
        with self._lock:
            if key and key in self._blocked:
                reason = "REPEATED_BLOCKED_REQUEST"
            elif key and key in self._pending:
                reason = "REQUEST_IN_PROGRESS"
            elif (self.reserve_enabled and remaining["main"] <= min(3, max(1, self.budget.max_model_calls // 4))
                  and not (tool == "get_place_details" and args.get("place_id")
                           in self.workspace.evidence_by_place_id)):
                reason = "CONVERGENCE_RESERVE"
            elif tool == "search_places" and _normalize(args.get("query")) in {
                    _normalize(n) for n in self.names}:
                reason = "USE_EXACT_IDENTITY"
            if not reason and key:
                self._pending.add(key)
        if reason:
            self.emit("research_blocked", tool=tool, fingerprint=key, reason_code=reason,
                      remaining=remaining)
            return key, {"status": "blocked", "reason_code": reason,
                "next_action": "Use verified places to draft and validate, or report missing evidence. "
                               "Use get_place_details for a named entity before discovery."}
        return key, None

    def finish(self, tool, key, before, result=None, cache_before=0):
        status = result.get("status") if isinstance(result, dict) else "error"
        errors = (result.get("errors") or result.get("lookup_errors") or ()) if isinstance(result, dict) else ()
        codes = [e.get("code") for e in errors if isinstance(e, dict) and
                 isinstance(e.get("code"), str) and e["code"].replace("_", "").isalnum()
                 and len(e["code"]) <= 64]
        with self._lock:
            self._pending.discard(key)
            if key and status in {"blocked", "budget_exceeded", "empty", "web_only_unlocated",
                                  "ambiguous", "research_unavailable", "extract_unavailable",
                                  "invalid_request", "error"}:
                self._blocked[key] = status
        self.emit("research_operation", tool=tool, fingerprint=key, status=status,
                  reason_codes=codes, before=before, after=self.remaining(),
                  cache_hits=max(0, self.router.usage.cache_hits-cache_before),
                  lookup_mode="discovery" if tool == "search_places" else
                      "exact" if tool == "get_place_details" else "web")

    @staticmethod
    def annotate(result):
        if not isinstance(result, dict):
            return result
        status = result.get("status")
        errors = result.get("errors") or result.get("lookup_errors") or ()
        codes = {e["code"] for e in errors if isinstance(e, dict) and isinstance(e.get("code"), str)}
        reason = ("PRIVACY_REJECTION" if any(isinstance(c, str) and
                  ("BLOCKED" in c or "SENSITIVE" in c or "CREDENTIAL" in c) for c in codes)
                  else "BUDGET_EXHAUSTED" if status == "budget_exceeded" or "budget_exceeded" in codes
                  else "PROVIDER_TIMEOUT" if "timeout" in codes
                  else "UNSUPPORTED_QUERY" if "INVALID_QUERY" in codes or "invalid_query" in codes
                  else "AMBIGUOUS_IDENTITY" if status == "ambiguous"
                  else "MISSING_IDENTITY_EVIDENCE" if status == "web_only_unlocated"
                  else "EMPTY_PROVIDER_RESULT" if status == "empty" else None)
        if reason:
            return {**result, "reason_code": reason,
                    "next_action": "Use verified evidence or a different public query. Report unresolved requirements honestly."}
        return result


class ReliabilityObserver:
    """Keep only structured counters and codes from model/tool observation."""
    def __init__(self, downstream=None):
        self.downstream = downstream
        self.model_events = []
        self._lock = threading.Lock()

    def bind_run(self, **kwargs):
        if self.downstream is not None:
            self.downstream.bind_run(**kwargs)

    def record(self, event_type, payload=None, **kwargs):
        payload = payload or {}
        safe = {k: payload[k] for k in (
            "est_input_tokens", "est_output_tokens", "reported_input_tokens",
            "reported_output_tokens", "reported_cache_hit_tokens", "reported_cache_miss_tokens",
            "latency_ms", "valid_tool_call_count", "invalid_tool_call_count",
            "error_count", "is_valid", "completion_ready", "before", "after",
            "remaining", "cache_hits", "fallback", "place_id_registered", "requests", "by_stage"
        ) if k in payload and (type(payload[k]) in (int, float, bool) or
                                k in {"before", "after", "remaining", "by_stage"} and
                                isinstance(payload[k], dict) and all(
                                    isinstance(a, str) and re.fullmatch(r"[a-z_]{1,40}", a)
                                    and type(b) is int for a, b in payload[k].items()))}
        for k in ("kind", "tool", "tool_name", "status", "reason_code", "lookup_mode",
                  "fingerprint", "termination_reason", "termination_detail", "error_type"):
            v = payload.get(k)
            if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", v):
                safe[k] = v
        if event_type in {"model_attempt_started", "model_attempt_finished", "model_attempt_failed",
                          "summary_attempt_started", "summary_attempt_finished", "summary_attempt_failed"}:
            with self._lock:
                self.model_events.append({"kind": event_type, **safe})
        if self.downstream is not None:
            self.downstream.record(event_type, safe)

    def record_validation_snapshot(self, report):
        self.record("validation_snapshot", {"is_valid": bool(report.get("is_valid")),
                                           "error_count": len(report.get("errors") or ())})

    def capture_final_grounding(self, workspace):
        if self.downstream is None:
            return
        # Keep the existing evidence projection while excluding unverified
        # model-supplied candidate names from the grounding keys.
        matches = {}
        public_keys = {name.casefold() for name in workspace.required_public_entities}
        for key, match in workspace.entity_matches.items():
            pid = match.matched_place_id
            place = workspace.evidence_by_place_id.get(pid)
            if (match.navigable and place is not None
                    and workspace.evidence_store.is_place_eligible(pid)):
                # Preserve the authorized request name for required-anchor lookup.
                # Provider display names may include a leading article.
                matches[key if key.casefold() in public_keys else place.name] = match
        self.downstream.capture_final_grounding(replace(workspace, entity_matches=matches))


def observe_reliability_http(fn):
    """Attach URL-free HTTP counts to opt-in results without changing default execution."""
    def finish(result, events):
        if result.metrics is None:
            return result
        counts = dict(Counter(e["stage"] for e in events))
        event = {"kind": "provider_http", "requests": len(events), "by_stage": counts}
        return replace(result, metrics=replace(result.metrics,
            reliability_diagnostics=(*result.metrics.reliability_diagnostics, event)))
    if inspect.iscoroutinefunction(fn):
        @wraps(fn)
        async def async_wrapper(*args, **kwargs):
            if not kwargs.get("planning_reliability_enabled", False):
                return await fn(*args, **kwargs)
            active = current_http_diagnostics()
            with (nullcontext(active) if active is not None else capture_http_diagnostics()) as events:
                start = len(events)
                result = await fn(*args, **kwargs)
            return finish(result, events[start:])
        return async_wrapper
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not kwargs.get("planning_reliability_enabled", False):
            return fn(*args, **kwargs)
        active = current_http_diagnostics()
        with (nullcontext(active) if active is not None else capture_http_diagnostics()) as events:
            start = len(events)
            result = fn(*args, **kwargs)
        return finish(result, events[start:])
    return wrapper
