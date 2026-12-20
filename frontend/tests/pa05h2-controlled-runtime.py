"""Local browser acceptance only. Use the real product worker with scripted intelligence."""
import os
import sys
import json
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from scripts.pa04d_controlled_runtime import guard

guard()
from langchain_core.messages import AIMessage
from app.agents.planner_agent.capabilities import SqlAlchemyTripFactsReader, InMemoryPlaceEvidenceReader
from app.agents.planner_agent.contracts import RouteEvidence, TransportMode
from app.domain.plans import planner_integration
from tests.test_planner_agent_pa01 import ScriptedChatModel
from tests.test_planner_pa03d_repair import setup_case
from dataclasses import replace


class LocalPlaces:
    provider_name = "local-acceptance"

    def search_places(self, **kwargs):
        _, problem, _, _, _, _, _ = setup_case("overlap")
        destination = kwargs.get("destination", "Chicago")
        places = list(problem.places.values())
        places.append(replace(places[0], place_id="c", name="Fixture 2",
            address="3 Fixture Square", latitude=places[0].latitude + 0.001))
        places.append(replace(places[0], place_id="d", name="Fixture 3",
            address="4 Fixture Square", latitude=places[0].latitude + 0.002))
        tags = ("culture",)
        if destination == "Paris" and os.environ.get("CADENSY_STAGE_A_PARIS_FIXTURE_CONTROL") == "1":
            # Synthetic diagnostic control only. No real destination facts are asserted.
            tags = ("culture", "art", "museums", "architecture", "neighborhoods", "photography", "cafes", "food")
        return tuple(replace(p, destination=destination, tags=tags, category="museum",
            duration_min=None, duration_type="self_paced", opens_hour=0, closes_hour=24,
            opening_hours_text=None, price_per_person=None if destination == "Chicago" else p.price_per_person)
            for p in places)


class LocalRoutes:
    provider_name = "local-acceptance"

    def get_route(self, **k):
        a, b = k["origin_place_id"], k["destination_place_id"]
        return RouteEvidence(f"local:{a}:{b}", a, b, k["origin_lat"], k["origin_lon"],
            k["destination_lat"], k["destination_lon"], f"{a}->{b}:walk", TransportMode.WALK,
            500, 600, "local-acceptance", "2027-03-01T09:00:00", walking_distance_m=500)


class DelayedScriptedModel(ScriptedChatModel):
    def _generate(self, *args, **kwargs):
        time.sleep(2)
        return super()._generate(*args, **kwargs)


def composition(factory):
    calls = [
        ("update_planning_skeleton", {"days": [{"day": 1, "activities": [
            {"id": ref, "purpose": "Visit a cultural attraction", "duration": 60,
             "uncertainty": "medium", "window": window}
            for ref, window in [("P01", [9, 11]), ("P02", [12, 14]), ("P03", [15, 18])]]},
            {"day": 2, "activities": [{"id": "P04", "purpose": "Visit a cultural attraction",
             "duration": 60, "uncertainty": "medium", "window": [9, 12]}]}]}),
        ("submit_planner_outcome", {"status": "incomplete", "summary": "Review the plan"}),
    ]
    model = DelayedScriptedModel(responses=[
        AIMessage(content="", tool_calls=[{"id": str(i), "name": name, "args": args}])
        for i, (name, args) in enumerate(calls)
    ] + [AIMessage(content="Done")])
    return dict(model=model, trip_reader=SqlAlchemyTripFactsReader(factory),
                place_reader=InMemoryPlaceEvidenceReader({"Chicago": LocalPlaces().search_places()}),
                geo_provider=LocalPlaces(), routing_provider=LocalRoutes(),
                web_search_providers=(), web_extract_providers=(),
                **planner_integration.product_planner_options())


if __name__ == "__main__":
    import uvicorn
    execute = planner_integration._execute

    async def traced(request, composition, candidates, timings, cancel_event, diagnostics):
        result = await execute(request, composition, candidates, timings, cancel_event, diagnostics)
        from app.agents.planner_agent.workspace_eligibility import workspace_eligibility
        admission = workspace_eligibility(candidates[0], candidates[0].brief) if candidates else None
        trace = Path(os.environ["CADENSY_E2E_RUNTIME_CONTROL_DIR"]) / "pa04d-trace.jsonl"
        trace.parent.mkdir(parents=True, exist_ok=True)
        with trace.open("a", encoding="utf8") as output:
            output.write(json.dumps({"status": result.status.value, "candidates": len(candidates),
                "diagnostics": diagnostics, "termination": result.metrics.termination_reason.value
                if result.metrics else None, "blocking_codes": admission.blocking_codes if admission else [],
                "review_codes": admission.review_codes if admission else []}) + "\n")
        return result

    planner_integration._execute = traced
    planner_integration.compose_next = composition
    os.environ["CADENSY_PLANNER_RUNTIME"] = "next"
    uvicorn.run("app.api.main:app", host="127.0.0.1", port=8000)
