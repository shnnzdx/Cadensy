from __future__ import annotations


def quote_ident(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def is_explicit_test_database_name(database_name: str) -> bool:
    normalized = database_name.strip().lower()
    if not normalized:
        return False
    return (
        normalized == "tripsync_test"
        or normalized.startswith("test_")
        or normalized.endswith("_test")
        or normalized.startswith("pytest_")
        or normalized.endswith("_pytest")
    )


def require_safe_test_database_name(database_name: str) -> None:
    if is_explicit_test_database_name(database_name):
        return
    raise RuntimeError(
        "Refusing destructive pytest database setup because TEST_DATABASE_URL "
        f"does not point at an explicitly test-only database: {database_name!r}"
    )


def snapshot_root_ids(session) -> tuple[set[str], set[str]]:
    """Return the Trip and User ids already committed before a test module's test starts."""

    from sqlalchemy import select

    from app.db.models import Trip, User

    return (
        set(session.scalars(select(Trip.id))),
        set(session.scalars(select(User.id))),
    )


def purge_roots_created_since(session, before: tuple[set[str], set[str]]) -> None:
    """Delete only Trips/Users committed since ``before`` and everything that depends on them.

    Direct-edit style tests commit through independent sessions, so the rolled-back ``db``
    fixture cannot clean them up.  The dependency walk follows declared foreign keys, so a new
    table that references a Trip, Plan, Membership or Item is cleaned without editing a list.
    """

    from sqlalchemy import delete, select

    from app.db.models import Base, Trip, User

    metadata = Base.metadata

    def purge(table, where, stack: tuple = ()) -> None:
        for child in metadata.tables.values():
            for fk in child.foreign_keys:
                if fk.column.table is not table:
                    continue
                key = (child.name, fk.parent.name)
                if key in stack:
                    continue
                parent_values = select(fk.column).where(where)
                purge(child, fk.parent.in_(parent_values), stack + (key,))
        session.execute(delete(table).where(where))

    trips_before, users_before = before
    trip_table, user_table = Trip.__table__, User.__table__
    new_trips = ~trip_table.c.id.in_(trips_before) if trips_before else trip_table.c.id.is_not(None)
    purge(trip_table, new_trips)
    new_users = ~user_table.c.id.in_(users_before) if users_before else user_table.c.id.is_not(None)
    purge(user_table, new_users)
