"""Local-only PA-04D composition. Never imported by the product application."""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agents.planner_agent.capabilities import SqlAlchemyTripFactsReader, InMemoryPlaceEvidenceReader
from app.agents.planner_agent.contracts import PlaceEvidence, RouteEvidence
from app.agents.planner_agent.providers import RawWebHit, RawExtractedPage


def guard():
    from sqlalchemy.engine import make_url
    url = make_url(os.environ.get("DATABASE_URL", ""))
    if (os.environ.get("APP_ENV") != "test" or os.environ.get("CADENSY_PA04D_CONTROLLED") != "1"
            or url.host not in ("localhost", "127.0.0.1", "::1")
            or not re.fullmatch(r"cadensy_pr06b4_e2e_[a-z0-9_]+_test", url.database or "")):
        raise RuntimeError("PA-04D requires an owned loopback disposable database")


CITIES = ("Chicago", "New York City", "Tokyo", "Lifecycle", "Unverified", "Violated", "Optional")


def places(city):
    prefix = city.lower().replace(" ", "-")
    return tuple(PlaceEvidence(
        place_id=f"fixture:{prefix}-{i}", name=f"{city} {name}", destination=city,
        category=category, address=f"{city} test district", latitude=41.88 + i * .001,
        longitude=-87.63, price_per_person=None if i == 1 else 10.0,
        duration_min=60, opens_hour=9, closes_hour=19, opening_hours_text="09:00-19:00",
        is_meal_venue=False, tags=(category, "culture" if i == 1 else "nature"))
        for i, (name, category) in enumerate((("Museum", "museum"), ("Garden", "park")), 1))


class FrozenResearch:
    provider_name = "pa04d_frozen_research"

    def search(self, *, query, **kwargs):
        city = next((c for c in CITIES if c.lower() in query.lower()), "Chicago")
        return (RawWebHit(title=f"{city} Museum tickets", url=f"https://tickets.example.test/{city.lower().replace(' ', '-')}",
            snippet=f"{city} Museum adult admission is 18 to 22 USD per person.",
            source_provider=self.provider_name, authority=90),)

    def extract(self, *, url, **kwargs):
        city = next((c for c in CITIES if c.lower().replace(" ", "-") in url), "Chicago")
        return RawExtractedPage(url=url, title=f"{city} Museum tickets",
            content=f"{city} Museum adult admission is 18 to 22 USD per person.",
            source_provider=self.provider_name)


class FrozenRoutes:
    provider_name = "pa04d_frozen_routes"

    def get_route(self, *, origin_place_id, destination_place_id, origin_lat, origin_lon,
                  destination_lat, destination_lon, mode, departure_time_iso=None, **kwargs):
        return RouteEvidence(route_evidence_id="fixture-route", origin_place_id=origin_place_id,
            destination_place_id=destination_place_id, origin_lat=origin_lat, origin_lon=origin_lon,
            destination_lat=destination_lat, destination_lon=destination_lon,
            direction_key=f"{origin_place_id}>{destination_place_id}", mode=mode,
            route_distance_m=600, estimated_duration_sec=600, walking_distance_m=600,
            provider=self.provider_name, retrieval_timestamp=datetime.now(timezone.utc).isoformat())


class ControlledModel(BaseChatModel):
    """Use only tool results to obtain dates and minted evidence identifiers."""
    step: int = 0
    city: str = "Chicago"
    day: str = ""
    source_id: str = ""
    route_id: str = ""
    seen_tool_ids: list[str] = []

    @property
    def _llm_type(self):
        return "pa04d-scripted-v1"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        # Synthetic private thresholds must never reach the model projection.
        if any(canary in str(message.content) for message in messages for canary in ("73.42", "81.73")):
            raise RuntimeError("Private acceptance canary reached model")
        for message in messages:
            if not isinstance(message, ToolMessage):
                continue
            try:
                data = json.loads(str(message.content))
            except (ValueError, TypeError):
                continue
            if not isinstance(data, dict):
                continue
            if message.id not in self.seen_tool_ids:
                self.seen_tool_ids.append(message.id)
                control = Path(os.environ["CADENSY_E2E_RUNTIME_CONTROL_DIR"])
                control.mkdir(parents=True, exist_ok=True)
                safe = {"tool": message.name, "status": data.get("status"),
                        "error_code": data.get("error_code"),
                        "errors": [e.get("code") for e in data.get("errors", []) if isinstance(e, dict)]}
                with (control / "pa04d-trace.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps(safe) + "\n")
            if message.name == "get_trip_planning_brief":
                self.city = data.get("destination", self.city)
                self.day = data.get("start_date") or data.get("planned_dates", [""])[0]
            if message.name == "read_web_page":
                self.source_id = data.get("evidence_id", "")
            if message.name == "get_route":
                self.route_id = data.get("route_evidence_id", "")
        if self.city == "Lifecycle" and self.step == 2:
            control = Path(os.environ["CADENSY_E2E_RUNTIME_CONTROL_DIR"])
            control.mkdir(parents=True, exist_ok=True)
            release = control / "pa04d-release"
            (control / "pa04d-entered").touch()
            deadline = time.monotonic() + 45
            while not release.exists():
                if time.monotonic() >= deadline:
                    raise RuntimeError("Local acceptance barrier timed out")
                time.sleep(.05)
        prefix = self.city.lower().replace(" ", "-")
        a, b = f"fixture:{prefix}-1", f"fixture:{prefix}-2"
        calls = [
            ("get_trip_planning_brief", {}),
            ("search_places", {}),
            ("search_web", {"query": f"{self.city} Museum tickets"}),
            ("read_web_page", {"url": f"https://tickets.example.test/{prefix}"}),
            ("record_research_fact", {"subject_place_id": a, "fact_type": "price",
                "value": {"min": 18, "max": 22}, "source_evidence_id": self.source_id,
                "supporting_excerpt": f"{self.city} Museum adult admission is 18 to 22 USD per person.",
                "currency": "USD", "unit": "per_person", "audience": "adult",
                "subject_entity_name": f"{self.city} Museum"}),
            ("get_route", {"origin_place_id": a, "destination_place_id": b, "mode": "walk"}),
            ("update_draft_itinerary", {"days": [{"day_index": 1, "day_date": self.day, "theme": "Culture",
                "activities": [{"place_id": a, "start_hour": 10, "duration_min": 60},
                               {"place_id": b, "start_hour": 12, "duration_min": 60}],
                "planned_legs": [{"origin_place_id": a, "destination_place_id": b, "mode": "walk",
                    "route_evidence_id": self.route_id, "buffer_min": 10}]}]}),
            ("validate_draft_itinerary", {}),
            ("submit_planner_outcome", {"status": "completed", "summary": "Ready"}),
        ]
        if self.city in ("Unverified", "Optional"):
            calls = [(name, args) for name, args in calls
                     if name not in ("search_web", "read_web_page", "record_research_fact")]
        if self.step >= len(calls):
            message = AIMessage(content="Done")
        else:
            name, args = calls[self.step]
            self.step += 1
            message = AIMessage(content="", tool_calls=[{"id": f"pa04d-{self.step}", "name": name, "args": args}])
        return ChatResult(generations=[ChatGeneration(message=message)])


def composition(factory):
    guard()
    research = FrozenResearch()
    return dict(model=ControlledModel(), trip_reader=SqlAlchemyTripFactsReader(factory),
        place_reader=InMemoryPlaceEvidenceReader({city: places(city) for city in CITIES}),
        web_search_providers=(research,), web_extract_providers=(research,),
        routing_provider=FrozenRoutes())


if __name__ == "__main__":
    guard()
    from app.domain.plans import planner_integration
    planner_integration.compose_next = composition
    os.environ["CADENSY_PLANNER_RUNTIME"] = "next"
    import uvicorn
    uvicorn.run("app.api.main:app", host="127.0.0.1", port=8000)

