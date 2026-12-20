"""Exercise the merged frontend serializers against PostgreSQL-backed APIs."""
import json
from pathlib import Path
import subprocess
from threading import Event
from uuid import uuid4

from app.domain import auth
from app.jobs.planning_generation import execute_claim
from tests.test_pa04c_generation_lifecycle import claim, enqueue
from tests.test_planner_pa04b_integration import product

ROOT = Path(__file__).resolve().parents[2]


def frontend_roundtrip(preference, changes=None):
    script = """
      import {hydratePreferenceForm, buildPreferenceSavePayload} from './trip/src/final/preferenceContract.js';
      let input = ''; for await (const chunk of process.stdin) input += chunk;
      const {preference, changes} = JSON.parse(input);
      const range = {start:'2027-07-10', end:'2027-07-10'};
      const form = {...hydratePreferenceForm({current:{}, preference, savedAvailability:range,
        tripRange:range, tripCurrency:'USD'}), ...changes};
      console.log(JSON.stringify({form, payload:buildPreferenceSavePayload({form,
        availability:range, tripRange:range, tripCurrency:'USD', toISODate:x=>x})}));
    """
    result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
        input=json.dumps({"preference": preference, "changes": changes or {}}),
        text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def test_merged_frontend_contract_roundtrip_privacy_and_revision(product, monkeypatch):
    factory, client, headers, _, _ = product
    owner = {"Authorization": headers["Authorization"]}
    response = client.post("/api/trips", headers=owner, json={"name":"Contract trip", "destination":"Chicago",
        "preferred_start_date":"2027-07-10", "preferred_end_date":"2027-07-10", "expected_group_size":2,
        "currency":"USD"})
    assert response.status_code == 200, response.text
    trip = response.json()
    owner["X-Trip-Id"] = trip["id"]
    with factory.begin() as db:
        account = auth.register(db, name="Contract member", email=f"{uuid4().hex}@example.test", password="test-password-123")
    member = {"Authorization":f"Bearer {account.token}", "X-Trip-Id":trip["id"]}
    invite = client.post(f"/api/trips/{trip['id']}/invite", headers=owner)
    joined = client.post(f"/api/invites/{invite.json()['token']}/account-join", headers=member, json={})
    assert joined.status_code == 200, joined.text
    base = f"/api/trips/{trip['id']}"
    constraints = []
    for scope in ("planned_transfers", "whole_day", None):
        params = {"max_km_per_day": 3}
        if scope: params["scope"] = scope
        r = client.post(base + "/constraints", headers=owner, json={"kind":"walk_limit", "params":params,
            "importance":"required", "visibility":"planning_only"})
        assert r.status_code == 200, r.text
        constraints.append(r.json()["id"])
    places = [{"id":str(i), "name":f"Owner Venue {i}", "intent":"required" if i % 2 else "preferred",
               "modelDisclosure":bool(i & 1), "providerLookup":bool(i & 2)} for i in range(6)]
    selections = [{"kind":"general", "label":"Culture", "model_disclosure":True},
                  {"kind":"custom", "label":"Private Owner Topic", "model_disclosure":False}]
    form = frontend_roundtrip(None, {"places":places, "interestSelections":selections,
        "hardConstraintsConfirmation":"specific"})
    saved = client.put(base + "/preferences/me", headers=owner, json=form["payload"])
    assert saved.status_code == 200, saved.text
    other = frontend_roundtrip(None, {"places":[{"id":"m", "name":"Member Private Venue", "intent":"required",
        "modelDisclosure":False, "providerLookup":True}], "hardConstraintsConfirmation":"none"})
    assert client.put(base + "/preferences/me", headers=member, json=other["payload"]).status_code == 200
    read = client.get(base + "/preferences/me", headers=owner).json()
    hydrated = frontend_roundtrip(read["preference"])
    assert hydrated["payload"]["place_requests"] == form["payload"]["place_requests"]
    assert [s["model_disclosure"] for s in hydrated["payload"]["interest_selections"]] == [True, False]
    assert "Member Private Venue" not in json.dumps(read)
    member_read = client.get(base + "/preferences/me", headers=member).json()
    assert "Owner Venue" not in json.dumps(member_read)
    scopes = [c["params"].get("scope") for c in read["constraints"] if c["kind"] == "walk_limit"]
    assert set(scopes) == {"planned_transfers", "whole_day", None}
    too_many = {**form["payload"], "place_requests":form["payload"]["place_requests"] + [
        {"name":"Seventh", "intent":"must_visit", "model_disclosure":False, "provider_lookup":False}]}
    assert client.put(base + "/preferences/me", headers=owner, json=too_many).status_code == 422
    omitted = dict(form["payload"])
    del omitted["place_requests"]
    assert client.put(base + "/preferences/me", headers=owner, json=omitted).status_code == 200
    assert len(client.get(base + "/preferences/me", headers=owner).json()["preference"]["place_requests"]) == 6
    run = enqueue((factory, client, owner, trip, None), "frontend-contract-run")
    assert client.put(base + "/preferences/me", headers=owner, json={**omitted, "place_requests":[]}).status_code == 200
    assert client.get(base + "/preferences/me", headers=owner).json()["preference"]["place_requests"] == []
    def forbidden(*args, **kwargs):
        raise AssertionError("stale run must not start the runtime")
    monkeypatch.setattr("app.domain.plans.planner_integration.compose_next", forbidden)
    execute_claim(factory, claim(factory), "worker-one", Event())
    status = client.get(base + f"/generation-runs/{run['run_id']}", headers=owner).json()
    assert status["safe_reason_code"] == "STALE_INPUT", status
