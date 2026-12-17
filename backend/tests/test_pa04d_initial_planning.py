"""PA-04D initial planning eligibility remains aligned with publication admission."""
from sqlalchemy import select

from app.db.models import Plan, PlanItem, Trip
from app.domain.plans.initial_publication import initial_planning_available
from tests.test_planner_pa04b_integration import product


def test_required_goal_cannot_publish_through_real_runner(product, monkeypatch):
    from threading import Event
    from app.agents.planner_agent.contracts import GoalRequirement, PlannerRequest
    from app.domain.plans import planner_integration
    from app.jobs.planning_generation import execute_claim
    from tests.test_pa04c_generation_lifecycle import enqueue, claim

    factory, client, headers, trip, _ = product
    monkeypatch.setattr(planner_integration, 'PlannerRequest', lambda **kwargs: PlannerRequest(
        **kwargs, requirements=(GoalRequirement('activity', 'Missing required venue'),)))
    run = enqueue(product)
    execute_claim(factory, claim(factory), 'worker-one', Event())
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}", headers=headers).json()
    assert status['state'] == 'blocked'
    with factory() as db:
        assert not db.scalars(select(PlanItem).where(PlanItem.plan_id == trip['plan_id'])).all()
        assert not db.get(Plan, trip['plan_id']).planning_publication


def test_membership_revision_does_not_hide_initial_planning(product):
    factory, _, _, trip, _ = product
    with factory.begin() as db:
        row = db.get(Trip, trip["id"])
        plan = db.get(Plan, trip["plan_id"])
        plan.revision += 3
        db.flush()
        assert initial_planning_available(db, row)
        db.add(PlanItem(plan_id=plan.id, day_index=1, day_date=row.preferred_start_date,
                        start_hour=10, title="Prior activity", place="Here", settledness="removed"))
        db.flush()
        assert not initial_planning_available(db, row)
