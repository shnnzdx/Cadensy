# PA-05H.2-Live Stage B execution readiness

**Historical readiness record.** The Owner subsequently authorized the frozen
hash and the one-shot run was consumed. See the
[Product Validation Report](pa05h2-live-stage-b-product-validation.md).

The [frozen manifest](../../../backend/evals/reports/pa05h2_stage_b/manifest.frozen.json)
binds the executable source to its execution commit. Its SHA-256 is
`865877ee3735ef513f2170f66572fcf57419db90e8a4c7c714a51b6df1711cd3`.
The accepted Stage A evidence and manifest remain unchanged.

## Execution boundary

The [entry point](../../../backend/evals/pa05h2_stage_b_entry.py) verifies the
manifest and source before launching the local disposable runtime. The exact
Owner-authorized hash is required for live mode. The exclusive local marker
is created immediately before the API and Worker start, after local setup.
The marker remains consumed on failure. Do not remove it or automatically retry.

The evaluation process binds `GEOAPIFY_API_KEY0` to the canonical variable.
The Worker uses the existing Stage A ledger with generation-owned sync and async
HTTP pools. Provider clients borrow the pools, and the async pool closes on
the serving loop. The three UI scenarios run sequentially with one generation
per city. The USD 0.20 model ceiling and approved request limits remain in force.
Exact Geoapify credit accounting is not required. Earlier unmeasured Unsplash
requests and possible charges remain disclosed in the manifest.

## Offline evidence

- [Browser results](../../../backend/evals/reports/pa05h2_stage_b/19be59b5be6d/scenarios.json)
  and [ledger](../../../backend/evals/reports/pa05h2_stage_b/19be59b5be6d/ledger.json)
  record the final launcher run with in-memory provider responses.
- The real local UI, API, Worker, Next Planner and PostgreSQL path ran for all
  three cities. Paris published a Workspace. Chicago and Lisbon returned
  blocked with the synthetic fixture. These results do not establish live quality.
- Three targeted Stage B tests passed. They cover shared accounting, client
  lifecycle, endpoint rejection, real transport construction and one-time
  marker behavior in a temporary directory.
- Frozen source verification passed. No live marker was consumed and no
  provider request was made. Live credential validity remains untested.

The existing product acceptance suite was not repeated. The launcher was
rerun offline after changing startup and marker placement. The live branch
has not been executed.

## Final evidence-capture adjustment

The Stage B browser journey now saves public submitted preferences, observed
progress and timestamps, available durable execution metrics and failure
categories. It captures the sanitized authoritative Workspace and its
scheduled activities, times, durations and evidence states before manual
actions. Masked desktop and mobile screenshots and a WebM made from masked
Plan frames are recorded. Successful Workspaces then exercise the existing
edit, pointer movement, discussion and approval paths. Action results and
subsequent snapshots are saved separately.

The [targeted offline capture check](../../../frontend/tests/pa05h2-stage-b-capture-check.mjs)
passed with a synthetic browser page and Workspace fixture. It verified public
field projection, progress, masked screenshots and WebM encoding. No city was
generated, no paid evidence was refreshed, and no provider request was made.
The manual product actions were not rerun during this check.

The previous manifest hash is superseded. The new hash binds the final
browser source and remains pending explicit Owner authorization.
