from dataclasses import replace

import httpx
import pytest

from app.agents.planner_agent.contracts import EntityResolutionStatus as Status
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter, ProviderUnavailableError
from evals.planner.pa05c1_provider import (
    DestinationBoundary, ExperimentalExactAdapter, SupportedAlias, resolve_experimental,
)


def row(i=1, **kw):
    return {"place_id": str(i), "name": "Civic Art Museum", "city": "Lake City",
            "state": "North State", "state_code": "NS", "country": "Exampleland",
            "country_code": "ex", "street": "Main Street", "result_type": "amenity",
            "formatted": "12 Main Street, Lake City, North State, Exampleland",
            "lat": 40.0, "lon": -70.0, **kw}


def adapter(rows, *, limit=20, calls=None):
    def respond(request):
        if calls is not None:
            calls.append(request)
        return httpx.Response(200, json={"results": rows})
    transport = httpx.MockTransport(respond)
    return ExperimentalExactAdapter(api_key="offline", candidate_limit=limit,
                                    transport=transport, async_transport=transport)


def places(rows):
    return adapter(rows).lookup_exact(entity_name="Civic Art Museum", destination="Lake City")


def resolve(rows, **kw):
    return resolve_experimental(name=kw.pop("name", "Civic Art Museum"), destination="Lake City",
        places=places(rows), boundary=DestinationBoundary("Lake City", state="North State",
            country="Exampleland", country_code="ex"), **kw)


def test_limits_and_single_request():
    calls = []
    rows = [row(i) for i in range(10)]
    result = adapter(rows, calls=calls).lookup_exact(entity_name="Civic Art Museum", destination="Lake City")
    assert len(result) == 10 and len(calls) == 1
    assert calls[0].url.params["limit"] == "20"
    assert GeoapifyPlacesAdapter._exact_params("x", "y")["limit"] == 10
    with pytest.raises(ProviderUnavailableError) as exc:
        adapter(rows, limit=10).lookup_exact(entity_name="x", destination="y")
    assert exc.value.code == "candidate_saturated"
    for limit in (0, 21, True, 1.5):
        with pytest.raises(ValueError):
            adapter([], limit=limit)


def test_async_one_request():
    import asyncio
    calls = []
    result = asyncio.run(adapter([row()], calls=calls).alookup_exact(entity_name="x", destination="y"))
    assert len(result) == len(calls) == 1
    assert calls[0].url.params["limit"] == "20"


def test_saturation_is_distinct_from_malformed():
    with pytest.raises(ProviderUnavailableError) as exc:
        places([row(i) for i in range(20)])
    assert exc.value.code == "candidate_saturated"
    for rows in ([None], [{"name": "missing id"}]):
        with pytest.raises(ProviderUnavailableError) as exc:
            places(rows)
        assert exc.value.code == "invalid_response"
    a = adapter([])
    with pytest.raises(ProviderUnavailableError) as exc:
        a._parse_exact(httpx.Response(200, content=b"{"), "Lake City")
    assert exc.value.code == "invalid_json"
    with pytest.raises(ProviderUnavailableError) as exc:
        a._parse_exact(httpx.Response(200, json={"results": None}), "Lake City")
    assert exc.value.code == "invalid_response"


def test_geography_and_competing_branches():
    assert resolve([row(), row(2, city="Other City"), row(3, country="Otherland",
        country_code="ot")]).status == Status.RESOLVED
    assert resolve([row(), row(2, formatted="99 Main Street, Lake City, Exampleland")]).status == Status.AMBIGUOUS
    assert resolve([row(), row(2, country=None, country_code=None)]).status == Status.AMBIGUOUS
    assert resolve([row(country="Otherland", country_code="ot")]).status == Status.WEB_ONLY_UNLOCATED
    assert resolve([row(country="Otherland", country_code="ex")]).status == Status.WEB_ONLY_UNLOCATED
    assert resolve([row(), row(1, city="Other City")]).status == Status.AMBIGUOUS


def test_alias_requires_independent_binding_and_provider_metadata():
    r = row(official_name="CAM")
    alias = SupportedAlias("Civic Art Museum", "CAM", "https://museum.example/visit")
    assert resolve([r], name="CAM").status == Status.WEB_ONLY_UNLOCATED
    assert resolve([r], name="CAM", supported_aliases=(alias,)).status == Status.RESOLVED
    assert resolve([row()], name="CAM", supported_aliases=(alias,)).status == Status.WEB_ONLY_UNLOCATED
    wrong = SupportedAlias("Other Museum", "CAM", "https://museum.example/visit")
    self_source = SupportedAlias("Civic Art Museum", "CAM", "https://api.geoapify.com/")
    for unsupported in (wrong, self_source):
        assert resolve([r], name="CAM", supported_aliases=(unsupported,)).status == Status.WEB_ONLY_UNLOCATED


def test_film_venue_cannot_inherit_museum_identity():
    alias = SupportedAlias("Civic Art Museum Films", "Civic Art Museum", "https://museum.example/film")
    assert resolve([row(name="Civic Art Museum Films", official_name="Civic Art Museum")],
        supported_aliases=(alias,)).status == Status.WEB_ONLY_UNLOCATED


@pytest.mark.parametrize("confidence", [None, 0, 0.9])
def test_confidence_does_not_establish_identity(confidence):
    assert resolve([row(rank={"confidence": confidence})]).status == Status.RESOLVED
    assert resolve([row(rank={"confidence": confidence}, street=None)]).status != Status.RESOLVED


def test_strict_identity_hints_and_invalidations():
    assert resolve([row()], address_hint="99 Main Street").status == Status.AMBIGUOUS
    assert resolve([row()], latitude=41, longitude=-70).status == Status.AMBIGUOUS
    p, = places([row()])
    invalid = replace(p, provenance=replace(p.provenance, verified=False))
    result = resolve_experimental(name=p.name, destination="Lake City", places=(invalid,),
        boundary=DestinationBoundary("Lake City"))
    assert result.status != Status.RESOLVED
