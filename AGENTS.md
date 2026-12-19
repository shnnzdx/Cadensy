# Cadensy agent entry point

Cadensy is a small pre-launch project. Make the smallest correct change, reuse
the established seam, and prove it with targeted executable evidence. Do not
infer current behavior from historical handoffs or generated output.

## Start here

1. Read `README.md` and `application_docs/README.md`.
2. Run `node harness/cli.mjs list` to discover a mapped feature. Run
   `node harness/cli.mjs validate` before relying on the map.
   See [`harness/README.md`](harness/README.md) for current Harness commands,
   local-runtime prerequisites, safety boundaries, and limitations.
3. For a mapped slice, use `node harness/cli.mjs verify <feature-id>` to see
   its declared checks, then add `--run` only when its prerequisites are met.
4. Read the feature-local source and tests named by the map before changing it.

The harness never reads environment files or secrets. Its three opt-in browser
runtime drivers (`assistant.durable-conversation`,
`plan.canvas-browser-acceptance`, and `frontend.product-browser-acceptance`)
share the local disposable-PostgreSQL safety contract: run
`node harness/cli.mjs runtime <feature-id>` to inspect prerequisites, and add
`--run` to start it.

## Canonical sources

- Product source: `frontend/`, `trip/`, `backend/`, and `shared/`.
- Current application contracts and non-Planner task evidence: `application_docs/`.
- Planner engineering phases, tasks, acceptance evidence and handoffs: `AI_enhanced/next-generation-agent/`.
- Product AI runtime (not coding-agent policy): `AI.md`,
  `AI_enhanced/README.md`, and `backend/app/agents/AI_AGENT_SUMMARY.md`.
- Generated copies are not source: `frontend/dist/`, `trip/dist/`, and
  `frontend/public/trip-app/assets/`. Rebuild an embedded Trip preview with
  `cd frontend && npm run build:trip-preview` when a `trip/` change needs it.

For backend work also read `backend/README.md` and `backend/LOCAL_DEV.md`.
For navigation/session/Plan-workspace changes, read the corresponding current
architecture entry in `application_docs/architecture/` before editing.

## Frozen seams

- `shared/trip-navigation-policy/` owns workspace destination and join policy.
- `shared/session-runtime/` owns `tripsync:*` persistence and request identity
  headers. Callers must not recreate that policy.
- `trip/src/final/plan-feature/PlanFeature.jsx` is the public Plan boundary;
  `usePlanInteractionRuntime` owns interaction state and
  `useAssistantChangeRequestFlow` owns drawer-local assistant flow.

Existing characterization tests enforce the session, navigation, and Plan
boundaries. Add a focused executable check when a recurring failure is not
already covered; do not substitute a long instruction for an enforceable rule.

Visual-only UI work may stay in the relevant UI component. If a change affects
where users go, session identity, or Plan interaction behavior, use the frozen
seam above instead of recreating that policy locally.

## Authorization and delivery

Run targeted checks first; use the local disposable runtime only for behavior
that needs browser evidence. Never use production data or credentials for it.
Agents may not merge, deploy, spend money, perform destructive cleanup, or
change production infrastructure without explicit Owner authorization.

Keep current contracts current in the same change. Put application task records in
`application_docs/tasks/`, application architecture in `application_docs/architecture/`,
and Planner-specific engineering records in `AI_enhanced/next-generation-agent/`.
Keep historical material in the established archive. Preserve evidence; do not
rewrite it to imply a newer state.
## GitHub Presentation

For README files, Mermaid diagrams, repository About/Topics, social preview, or
release notes, follow the [GitHub presentation and release-writing standard](application_docs/designs/github-presentation/README.md).
