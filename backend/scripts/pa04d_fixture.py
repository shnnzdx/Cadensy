"""Synthetic accounts and read-only database assertions for PA-04D."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pa04d_controlled_runtime import guard
guard()
from app.db.session import SessionLocal
from app.db.models import User, Plan, PlanItem, TimeCard, TripMembership
from app.domain.auth import hash_password
from sqlalchemy import select, func

if sys.argv[1] == "seed":
    accounts = [{"email": f"pa04d-{n}@example.test", "password": "LocalAcceptance123!"}
                for n in ("organizer", "a", "b")]
    with SessionLocal.begin() as db:
        for n, account in enumerate(accounts):
            db.add(User(name=f"Acceptance {n}", email=account["email"],
                        password_hash=hash_password(account["password"])))
    # This file is in the runner's owned temporary directory and is removed on exit.
    Path(sys.argv[2]).write_text(json.dumps(accounts), encoding="utf-8")
elif sys.argv[1] == "check":
    trip_id = sys.argv[2]
    with SessionLocal() as db:
        plan = db.scalar(select(Plan).where(Plan.trip_id == trip_id))
        if not plan:
            raise SystemExit("missing plan")
        count = lambda model: db.scalar(select(func.count()).select_from(model).where(model.plan_id == plan.id))
        print(json.dumps({"activities": count(PlanItem), "times": count(TimeCard),
                          "published": bool(plan.planning_publication), "revision": plan.revision,
                          "range_costs": sum((i.planning_evidence or {}).get("cost", {}).get("kind") == "range"
                              and (i.planning_evidence or {}).get("cost", {}).get("upper_reliable") is True
                              for i in db.scalars(select(PlanItem).where(PlanItem.plan_id == plan.id))),
                          "unknown_costs": sum((i.planning_evidence or {}).get("cost", {}).get("kind") == "unknown"
                              for i in db.scalars(select(PlanItem).where(PlanItem.plan_id == plan.id))),
                          "routes": sum(bool(i.incoming_route) for i in db.scalars(select(PlanItem).where(PlanItem.plan_id == plan.id))),
                          "hours": sum(bool((i.planning_evidence or {}).get("opening_hours", {}).get("verified"))
                              for i in db.scalars(select(PlanItem).where(PlanItem.plan_id == plan.id))),
                          "members": db.scalar(select(func.count()).select_from(TripMembership).where(
                              TripMembership.trip_id == trip_id, TripMembership.status.in_(("joined", "preferences_submitted"))))}))
else:
    raise SystemExit("unknown command")
