# Option C invite cleanup runbook

This runbook describes Rev 1 (`c0a1e8d4b5f2`) and Rev 2 (`c0b2f9e5a6d3`).
Shipping the revisions does not authorize executing them. Production
migration, including the Rev 2 cleanup, needs explicit Owner approval at
execution time.

## Rev 1 window

Rev 1 and Rev 2 require an approved maintenance window. **Do not scale the backend service to zero:** Gate M checks that the service is ACTIVE and has running tasks. The earlier scale-to-zero suggestion is superseded.

Use an Owner-approved maintenance procedure to stop external and background writes while retaining the running service required by Gate M. The reported readiness plan uses an ALB 503 rule and DISABLE_SCHEDULER=1; inspect existing ALB and scheduler state and verify write quiescence before execution. This document does not authorize or verify those controls. Confirm the actual start revision and backup/restore evidence before proceeding. The normal start c8e1d4a90b27 uses recovery mode; intermediate c0a1e8d4b5f2 recovery is separately approved. See the [active workflow inventory](../../../.github/workflows/README.md).

The [original design and addendum](../../../application_docs/designs/option-c-invite/README.md) are historical design evidence, not execution authority.

The first statements are hard-coded:

```sql
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '60s';
```

`lock_timeout` bounds lock acquisition. `statement_timeout` bounds statement
runtime. Then, before any `ALTER`, Rev 1 locks in this order and holds the
locks until commit:

1. `LOCK TABLE trip IN ACCESS EXCLUSIVE MODE`
2. `LOCK TABLE invite_link IN ACCESS EXCLUSIVE MODE`
3. `LOCK TABLE plan IN ACCESS EXCLUSIVE MODE`

A concurrent old-app `plan_item` INSERT conflicts with these locks and can
deadlock with Rev 1. The 2 second `lock_timeout` aborts Rev 1 and rolls the
transaction back. Rev 1 does not revoke invites and it does not create the
one-active-invite index.

## What Rev 2 does

One Alembic transaction. The first statements are:

```sql
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '60s';
```

Those values are a starting point. They have not been dry-run against
production. Gate M's statement bound is 1800 seconds.

Then lock, in this order, before any data change:

1. `trip`
2. `invite_link`
3. `plan`

Each lock is `ACCESS EXCLUSIVE`.

The marker table `cadensy_invite_cleanup_marker` is created empty by Rev 1
and is not an ORM model. `alembic/env.py` excludes it from autogenerate.
`create_all` does not create it. The application never reads it.

Before changing rows, read the marker:

- If `name = 'rev2_first_apply'` is absent, this is the first apply.
- If that row is present, this is a re-run. A re-run includes Rev 2
  downgrade followed by upgrade, because downgrade drops only
  `ux_invite_link_one_unrevoked_per_trip` and leaves the marker in place.

Both applies:

1. Stamp null `token_scheme` to `legacy_random`.
2. Revoke unrevoked non-HMAC rows in place. The predicate is
   `revoked_at IS NULL AND NOT (token_scheme = 'hmac_v1' AND key_id IS NOT NULL)`.
   An unscoped `WHERE revoked_at IS NULL` is forbidden.
3. Assert zero unrevoked non-HMAC rows remain.
4. `CREATE UNIQUE INDEX IF NOT EXISTS ux_invite_link_one_unrevoked_per_trip`.

First apply only:

5. Assert `final_plan_approval` is empty. If it is not, abort the whole
   transaction. Do not delete approval rows. A failed first apply leaves no
   marker row.
6. Insert the marker.

Invite rows are never deleted. Activation events stay attached.

## Re-run after go-live

Any post-go-live re-run requires explicit Owner authorization at execution
time. A re-run preserves live HMAC links and existing approvals and revokes
only unrevoked non-HMAC rows. It does not repeat the empty-approval assertion.

## Downgrade

Rev 2 downgrade drops only the unique active-invite index. It does not
un-revoke rows and does not delete the marker.

Rev 1 downgrade refuses when any `hmac_v1` invite row exists or any
`final_plan_approval` row exists. An empty database downgrade drops the
marker table.
