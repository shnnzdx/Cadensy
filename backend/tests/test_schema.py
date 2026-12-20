"""数据库自己守的规矩。

这些测试证明的不是"代码记得检查",而是"就算代码忘了检查,数据库也会拦下来"。
应用层的 bug 会有;这一层的保证不会。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.db.models import (
    MemberConstraint,
    MemberConstraintPrivate,
    PlanChange,
)


# ————————— 私密原文和判定数据是两张表 —————————


def test_private_wording_lives_in_a_separate_table(db, trip_setup):
    """判定引擎读的那张表里,查不到用户写的那句话。"""
    constraint = MemberConstraint(
        trip_membership_id=trip_setup["organizer"].id,
        kind="time_window",
        importance="required",
        params={"earliest_hour": 9.0},
    )
    db.add(constraint)
    db.flush()
    db.add(
        MemberConstraintPrivate(
            constraint_id=constraint.id,
            original_text="化疗后早上起不来",
            visibility="planning_only",
        )
    )
    db.flush()

    fetched = db.query(MemberConstraint).filter_by(id=constraint.id).one()
    assert not hasattr(fetched, "original_text")
    assert fetched.params == {"earliest_hour": 9.0}

    columns = {c.name for c in MemberConstraint.__table__.columns}
    assert "original_text" not in columns
    assert "visibility" not in columns


# ————————— 流水账 —————————


def test_changes_accumulate_instead_of_overwriting(db, trip_setup):
    """三条路径都只往流水账追加,不覆盖。改了几次、每次怎么来的,永远查得到。"""
    # PostgreSQL now() is constant within a transaction. Give these entries
    # distinct timestamps so ordering does not depend on random primary keys.
    start = datetime(2027, 1, 1, tzinfo=timezone.utc)
    for index, (origin, patch) in enumerate((
        ("ai_generate", {"title": "Art Institute of Chicago"}),
        ("notice", {"start_hour": 15.5}),
        ("round", {"title": "Park + café break"}),
    )):
        db.add(
            PlanChange(
                plan_id=trip_setup["plan"].id,
                plan_item_id=trip_setup["item"].id,
                origin=origin,
                patch=patch,
                applied_at=start + timedelta(seconds=index),
            )
        )
    db.flush()

    log = (
        db.query(PlanChange)
        .filter_by(plan_item_id=trip_setup["item"].id)
        .order_by(PlanChange.applied_at)
        .all()
    )
    assert [c.origin for c in log] == ["ai_generate", "notice", "round"]

    current = {}
    for entry in log:
        current.update(entry.patch)
    assert current == {"title": "Park + café break", "start_hour": 15.5}


def test_notices_do_not_store_who_did_it(db, trip_setup):
    """通知表故意没有 actor 字段 —— 存了早晚会被某个接口带出去。"""
    from app.db.models import UpdateNotice

    columns = {c.name for c in UpdateNotice.__table__.columns}
    assert "actor_membership_id" not in columns
    assert "actor_id" not in columns
    assert "user_id" not in columns
