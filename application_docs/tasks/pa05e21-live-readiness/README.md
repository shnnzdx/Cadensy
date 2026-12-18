# PA-05E.2.1 Live readiness

Offline engineering evidence for the next PA-05E.3 Chicago L01 experiment. The candidate remains **NOT_AUTHORIZED**. No live experiment was started. Architect review and independent Owner authorization remain outstanding.

## Decision

**READY WITH KNOWN RISKS** for a separately authorized single attempt. The real graph and production adapters were exercised with scripted chat and mock HTTP. This establishes wiring and bounded behavior. It cannot establish actual model quality, provider availability, current venue facts, billing, or successful completion of L01.

No blocking issue was observed in the tested paths. The L01-shaped scripted preflight intentionally supplies only one day and finishes incomplete in both modes. It demonstrates wiring and safe retention, not a completed live itinerary. The frozen dates are checked before a future run.

## Findings

| Finding | Change and evidence |
| --- | --- |
| P1-A | The offline evaluator snapshots structured caller time constraints separately from model intents and the scheduled draft. In S4 the caller's two 09:00–10:00 windows remain unchanged. The revised second intent and final activity move to 13:00–14:00. Original satisfaction is 1/2, revised intent alignment 2/2, one compromise and zero unauthorized hard relaxations. Model-only windows have unknown user satisfaction. Separate probes cover hard changes and authorized soft trade-offs. |
| P1-B | The automatic extractor requires an explicit venue and locality, a single canonical claim, and no unresolved qualifications. Independent citation checks reject unrelated venues, branch names, conditional free admission, conflicting daily ranges or prices, historical prices and untrusted instructions. The evidence pipeline is exercised through completion eligibility. |
| P1-C | DraftProgression now uses the same `candidate_quality.assess` as EvidencePlanning. Existing authorization, revision, cancellation and independent validation fences remain in force. Missing evidence is distinguished from safety errors, and equal candidates preserve the existing draft. |
| P1-D | Semantic schemas, conditional prompt guidance and bounded workspace projections expose intents, estimates, draft schedules and feedback. Scripted A–F exercise the real graph in sync and async. The frozen candidate explicitly enables all five flags without changing defaults. |

## Preference provenance

Structured `hard_constraints` and `flexible_constraints` come from the authorized trip brief. Member required and flexible constraints retain their respective categories and are projected without member identities. Only explicit `time_window` constraints with both endpoints are included in the offline evaluation. Free text, interests and incomplete windows remain unknown. `ActivityIntent` purposes, priorities, windows and uncertain duration estimates are model proposals. Revised intents remain proposals. The optimizer produces the final schedule and the independent validator evaluates it against the authorized brief. The evaluator uses immutable caller snapshots and never promotes model windows to user preferences. This evaluation does not add a production preference data model or infer consent to trade-offs.

## Fact audit

The [case report](../../../backend/evals/reports/pa05e21_live_readiness_offline_v1/facts.json) records the target, expected outcome, stage results and failure stage for 38 synthetic pages. Search-only cases never fetch a page. Candidate extraction, recording, semantic verification, effective facts and completion are evaluated independently. The positive class describes the target claim supported by the fixture, including formats the narrow extractor cannot safely interpret. Ambiguous and negative cases are counted as negatives for precision. Recall is measured against positive cases only.

| Scope | Cases | Correct accept | Correct reject | False accept | False reject | Precision | Recall | Ambiguous | Constraint eligible |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Hours | 13 | 1 | 6 | 0 | 6 | 100% | 14.3% | 4 | 1/13 |
| Price and identity | 25 | 1 | 21 | 0 | 3 | 100% | 25% | 8 | 1/25 |
| Total | 38 | 2 | 27 | 0 | 9 | 100% | 18.2% | 12 | 2/38 |

These figures describe the fixture set only. The extractor accepts narrow single-line 24-hour daily schedules and adult prices in the requested currency per person. It abstains on most weekly tables, AM/PM, date exceptions, multi-audience prices, ranges and ambiguous identities. The manual citation verifier and effective fact rules remain separate checks. The historical extractor could associate another venue's price with a target name elsewhere on the page. The new adversarial tests cover that case and conditional or conflicting claims.

Future structured LLM extraction is worth evaluating after the live experiment. A candidate should carry subject ID, fact type, value, currency, unit, audience, date, exact excerpt, source evidence ID, uncertainty and conflicts. The existing evidence store, independent semantic verifier and completion rules must remain authoritative. No extraction model or budget was added.

## Runner and observability

The [offline results](../../../backend/evals/reports/pa05e21_live_readiness_offline_v1/results.json) include graph scenarios, sync/async observations, the flag matrix, timeout and L01-shaped mock preflight. The [candidate manifest](../../../backend/evals/reports/pa05e21_live_readiness_offline_v1/candidate_manifest.json) records the source and configuration fingerprints, `PREFLIGHT_ONLY`, `NOT_AUTHORIZED` and `live_started=false`. No live output directory is created by preflight. A future run requires explicit Owner and quota authorization, matching fingerprints, valid dates, a clean worktree and a new output directory created exclusively. Existing records are never reused.

The frozen model is `deepseek-v4-flash`, thinking disabled, temperature 0.2, output limit 2048 and request timeout 45 s. Limits remain 12 main calls, 3 summary calls, 24 tools, 6 place units, 6 searches, 4 extracts, 8 routes and 120 s overall. Provider timeout is 12 s, retries zero and failover disabled. At most 30 provider HTTP requests are implied by two requests per place query plus the other limits. This is an upper bound under the frozen adapter assumptions, not a guarantee of completion within 120 s. Real token usage and cost are unknown until a separately authorized run.

The summary records explicit tool purposes, model roles and counts, intent updates and duration estimates, draft milestones, program research and deduplication, repair requests and the next successful intent update after feedback, validation and completion codes, budget and termination. A response count means a successful update following feedback, without asserting model intent. Unknown purposes and missing usage remain unknown. No hidden reasoning, raw private text or credentials are included.

## Risks and follow-up

- **Blocking issues** None observed in the offline checks. A changed source fingerprint, existing output, expired dates or missing authorization blocks a future run.
- **Experimental risks** Low extraction recall, narrow identity and source matching, optional context truncation, real model interpretation, provider failures and deadline exhaustion may leave the result incomplete. Synthetic precision does not establish internet accuracy. Provider quota, actual billing and external availability were not checked.
- **Future improvements** Evaluate structured candidate extraction against reviewed public samples and independently verified evidence. Improve coverage only with measured, safe formats. Add explicit preference provenance if product requirements later need free-text interpretation.

## Reproduction

From `backend` use the project virtual environment. Set `PYTHON_DOTENV_DISABLED=1`, `MOCK_AI=1`, `DISABLE_SCHEDULER=1` and clear Geoapify key environment variables for offline commands. Do not supply real credentials.

```powershell
.\.venv\Scripts\python.exe -m evals.planner.pa05e21_report --output evals/reports/pa05e21_live_readiness_offline_v1
.\.venv\Scripts\python.exe -m pytest --noconftest tests/test_pa05e21_live_readiness.py -q
.\.venv\Scripts\python.exe -m pip check
```

From the repository root run `node harness/cli.mjs list`, `node harness/cli.mjs validate` and `node harness/cli.mjs verify planner.product-acceptance --run`. The last command runs its declared offline check only. PostgreSQL and browser runtime drivers were not run. The offline regression suite excludes `*_pg.py` and `*integration.py` and runs with `--noconftest` to avoid database setup.

The final local regression passed 577 tests across 37 files. It includes PA-05E.1, E.2, D.1, entity eligibility, semantic verification, privacy, SSRF, budget, cancellation and sync/async tests. `pip check` passed. Harness validation passed for seven features and the declared Planner check passed one Node test. To reproduce the Python selection from `backend` run the following after setting the offline environment above.

```powershell
$tests = Get-ChildItem tests -File | Where-Object {
    ($_.Name -like 'test_planner_agent*.py' -or $_.Name -like 'test_planner_pa*.py' -or
     $_.Name -like 'test_pa05*.py' -or $_.Name -eq 'test_telemetry_privacy.py' -or
     $_.Name -eq 'test_agent_execution_lifecycle.py' -or $_.Name -eq 'test_planner.py') -and
    $_.Name -notlike '*_pg.py' -and $_.Name -notlike '*integration.py'
} | ForEach-Object { 'tests/' + $_.Name }
.\.venv\Scripts\python.exe -m pytest --noconftest @tests -q --tb=short
```
