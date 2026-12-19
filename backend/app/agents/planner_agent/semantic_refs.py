"""Run-local references for the discovery model boundary. Canonical IDs stay in the workspace."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class SemanticPlaceRefs:
    by_ref: dict[str, str]

    @classmethod
    def create(cls, place_ids: Iterable[str]) -> "SemanticPlaceRefs":
        return cls({f"P{i:02d}": pid for i, pid in enumerate(dict.fromkeys(place_ids), 1)})

    def display(self, value: str) -> str:
        # Replace longer IDs first so a prefix cannot shadow another ID.
        for ref, pid in sorted(self.by_ref.items(), key=lambda item: -len(item[1])):
            value = value.replace(pid, ref)
        return re.sub(r"geoapify:[A-Za-z0-9_-]+", "[unavailable]", value)

    def resolve(self, ref: str, workspace: Any) -> str:
        pid = self.by_ref.get(ref)
        if (pid is None or pid not in workspace.evidence_by_place_id
                or not workspace.evidence_store.is_place_eligible(pid)
                or workspace.candidate_decisions.get(pid) == "discarded"):
            raise ValueError("UNKNOWN_OR_UNAVAILABLE_PLACE_REFERENCE")
        return pid

    def project(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.display(value)
        if isinstance(value, dict):
            return {self.display(k) if isinstance(k, str) else k: self.project(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.project(v) for v in value]
        return value
