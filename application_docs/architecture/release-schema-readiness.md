# Release Schema Readiness

This is the current release contract for the additive CW-07 schema target `d31f07b4c82a`. The release workflow is an operational tool; this document does not assert that production is on any particular Alembic revision. Production schema state remains **UNKNOWN** until an Owner-authorized read-only verification records it.

## Accepted upgrade inputs

The advisory-locked runner accepts only the recognized current schema heads `e5f6a7b8c9d0` (V040), `aa1c0d1e0001` (CW-01), and `b6c06f4e1a20` (CW-06) for the forward CW-07 chain. Unknown, multiple, empty, or ahead revisions fail closed. The legacy V035 head `d4e5f6a7b8c9` remains a separately gated disposal transition and still requires its explicit Owner confirmation, maintenance window, and verified snapshot evidence.

The CW-07 migration only adds a nullable Plan identity to approval records and a composite same-Trip foreign key. No historical approval is guessed or backfilled. The target catalog verifier checks the added column and foreign key as well as the retained V040/CW schema and realtime trigger contract.

## Release sequence

1. Verify source SHA ancestry, successful required CI provenance, image digests and source tags, AWS account/region, RDS identity, and ECR lifecycle protections.
2. For every schema change, take and verify an appropriate database snapshot and record the maintenance/recovery reference. Keep the V035 disposal flow's existing full-service quiescence gates.
3. Run the migration image with the exact recognized start revision, target `d31f07b4c82a`, PostgreSQL advisory lock, bounded timeout, and catalog verification. Stop on start mismatch, timeout, runner failure, or target mismatch; preserve evidence and do not retry an uncertain migration.
4. Promote the compatible backend runtime, then the frontend when the release component includes it. Run health and authenticated smoke checks for session, membership, Canvas editing, approvals, validation, and export.
5. Verify the final task definitions and image digests, database head, current approval/export behavior, realtime updates, logs, and service health; record actual evidence before declaring the release complete.

The nullable addition is compatible with old runtimes that do not reference the column. The new runtime treats legacy approvals as needing re-approval. A runtime rollback does not authorize Alembic downgrade; prefer a reviewed forward repair unless an Owner approves a separately evidenced recovery plan. A database restore is a distinct, data-affecting operation and requires its own approval.

No production migration, deployment, ECS task, RDS connection, or cloud spend was performed for this engineering change.

## Security release blockers

The CW-07 audit used the checked-in Trip lockfile and `npm audit` on 2026-12-16. The production dependency tree includes `react-router` / `react-router-dom` **6.30.4** (Trip uses Declarative `<Routes>`/`<Route>`). npm reports **one high and one moderate production dependency finding**. The high route-matching ReDoS advisory affects Declarative Mode and lists `7.18.3` as the first patched React Router line; the current v6 line is outside the vendor-supported versions. The moderate redirect-to-XSS advisory affects `react-router-dom` 6.30.4 and lists 6.30.6 as fixed. See the [route matching advisory](https://github.com/remix-run/react-router/security/advisories/GHSA-x8j4-g9rr-8j87) and [redirect advisory](https://github.com/remix-run/react-router/security/advisories/GHSA-jjmj-jmhj-qwj2).

This is a **pre-production release blocker** pending an isolated React Router upgrade and navigation/session/product-wide regression. Do not hide it with a clean CW-07 feature test result. Plan a supported 7.x migration (or a vendor-supported alternative) in a separate security change; do not use `npm audit fix --force` or bundle a major router migration into finalization.

The full development dependency audit reported seven findings total: the two production React Router findings plus five development-tree findings in Vite/esbuild, nanoid, semver, and source-map-js. The locked Vite version is 5.4.21 and the audit proposes Vite 8.4.4, a major jump. Record and handle those in the same separate dependency-maintenance review; test changes to the development server/build chain independently.

The route callback in `trip/src/final/FinalApp.jsx` passes `command.to` to `navigate`, but source search found no current invocation of its `onCommand` callback in the Plan feature flow. The shared route codec and navigation policy remain the required seams if a producer is introduced. Recheck this before any future wiring; do not duplicate policy in the callback.
