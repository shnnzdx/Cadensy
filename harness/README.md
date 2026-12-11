# Cadensy Engineering Harness

Status: current repository guide
Last reviewed: 2026-12-10

The Harness is Cadensy's small, repository-owned discovery and verification
layer. It maps selected product seams to their real source, tests, and bounded
runtime checks. It does not replace product architecture, CI, or human release
authorization.

## Discover a feature

The source of truth is [`feature-map.json`](./feature-map.json). Start by
validating it, then list the supported feature slices:

```powershell
node harness/cli.mjs validate
node harness/cli.mjs list
node harness/cli.mjs doctor
```

`doctor` only reports local dependency presence; it never reads environment
files or secrets. It does not prove database, browser, or provider readiness.

## Use the CLI

```powershell
# Print the selected feature's declared tests and prerequisites.
node harness/cli.mjs verify <feature-id>

# Run only that feature's declared targeted checks.
node harness/cli.mjs verify <feature-id> --run

# Print a feature's guarded browser-runtime command without executing it.
node harness/cli.mjs runtime assistant.durable-conversation

# Run the disposable local browser acceptance flows.
node harness/cli.mjs runtime assistant.durable-conversation --run
node harness/cli.mjs runtime plan.canvas-browser-acceptance --run
node harness/cli.mjs runtime frontend.product-browser-acceptance --run
```

Read the printed prerequisites before adding `--run`. The mapped `verify`
checks are targeted contracts, not an all-repository test command. The runtime
driver currently exists only for `assistant.durable-conversation`.

## Local runtime prerequisites and safety

The browser runtime needs a local PostgreSQL service on `127.0.0.1:5432`, the
repository's `backend/.venv`, installed `frontend/` and `trip/` dependencies,
and a preinstalled Playwright Chromium. It uses deterministic local fixtures
and a fake deterministic assistant runtime; it is browser/API behavior evidence,
not real-provider or model-quality acceptance.

The driver enforces these boundaries:

- localhost PostgreSQL only;
- a unique `cadensy_pr06b4_e2e_*_test` database name;
- refusal to overwrite an existing database;
- cleanup limited to resources it created; and
- no production credentials, production data, deployment, or paid-provider call.

It creates and drops its disposable database through Python programs delivered
on standard input, avoiding PowerShell command-line quoting of embedded SQL.
The runner stops its child processes and removes its temporary run directory in
`finally`; inspect its result before treating cleanup as verified.

## Extend it deliberately

For a recurring feature seam, add a focused entry to `feature-map.json` with
real source anchors, existing or new targeted tests, executable check commands,
invariants, and recovery guidance. Add a `runtime` declaration only when the
feature has an owned, disposable, local-only runtime with explicit safety
metadata. Then run:

```powershell
node harness/cli.mjs validate
node --test harness/harness-lib.test.mjs
```

Keep the map small. A feature entry is useful only when it reduces discovery
time and points to executable verification; it is not a catalog of all code.

## Current capabilities and limits

The map currently covers V0.4 release controls, direct itinerary editing, and
durable assistant conversations. It can validate anchors, show prerequisites,
run declared targeted checks, and run the one disposable Chromium flow.

It does not replace broad regression coverage, prove live-production state,
validate real AI-provider quality, or provide a browser flow for every feature.
Use generated browser/API evidence only for the behavior actually exercised.

## History

The V1 construction decisions, CI evidence, and first real-runtime records are
preserved in the [historical engineering record](../application_docs/tasks/agent-native-engineering-harness/README.md).
