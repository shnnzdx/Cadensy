# Section 04 — Engineering Workflow & Harness Delivery Archive

*From diagnosis to landed implementation: closing the Architecture North Star Section 4 acceptance gaps without touching Planner internals or CI shards.*

**Status:** Implemented and merged to `main` via [PR #161](https://github.com/shnnzdx/Cadensy/pull/161) (merge commit [`4bc4124`](https://github.com/shnnzdx/Cadensy/commit/4bc4124a6079c426b6d22b518e94d8e414cd65fe), implementation commit [`cf15a5d`](https://github.com/shnnzdx/Cadensy/commit/cf15a5d384ae294dec1d0e9ef788593fc90a4ffe) on base [`078414c`](https://github.com/shnnzdx/Cadensy/commit/078414c49501b5b343835d64ad24e520e89d6934), 2026-12-18). This archive preserves the diagnosis, design decisions, file ledger, executed verification evidence, and remaining limitations. It does not authorize deployment, spend, or out-of-scope refactors.

[Architecture North Star](../README.md) · [Engineering Harness](../../../../harness/README.md) · [Feature Map](../../../../harness/feature-map.json) · [PE-10 Core Archive](../../preference-experience-v2/01-core-delivery/README.md) · [Application index](../../../README.md)

## 1. Baseline & Diagnosis

Before PR #161 (at `main` `078414c`), Cadensy already had a working 11-feature Harness V1 (`validate`, `list`, `impact`, `doctor`, `verify`, `runtime`) and a `frontend-regression` CI harness step. Auditing it against [Architecture North Star Section 4](../README.md#4-engineering-workflow-and-harness) surfaced five concrete acceptance gaps:

| # | Gap Diagnosed at `078414c` | Impact on Contributors & Agents |
| --- | --- | --- |
| **G1** | **Missing ownership & tier metadata**: `harness/feature-map.json` had no `owner`, `task_home`, or `evidence_tier` fields. | Contributors could not identify feature ownership, canonical task docs, or proportionate evidence rules from one command. |
| **G2** | **Flat `impact` output**: `harness impact` listed matched features and `verify` previews, but did not compute the proportionate evidence checklist from Section 4's 4-tier table. | Risk of either under-verifying privacy/schema changes or over-running heavy checks on narrow fixes. |
| **G3** | **Opaque `verify --run` exit status**: `verify --run` ran commands sequentially and only propagated exit codes, with no dated summary distinguishing `PASSED`, `FAILED`, and `SKIPPED` checks. | Missing local prerequisites (e.g., unavailable executables or non-Windows shells) or filtered checks could be conflated with test failures. |
| **G4** | **Unmapped PE-10 inference protection**: Newly landed PE-10 (`probing_defense.py`, caller-scoped `validate_my_constraints`, P3 copy, and adversarial PostgreSQL suite) had no dedicated Harness slice. | Edits to PE-10 privacy boundaries showed up as unmapped in `harness impact`. |
| **G5** | **Windows-only `doctor` & docs-only CI blind spot**: `doctor` checked only `backend/.venv/Scripts/python.exe`, and `documentation-ci` did not run `harness validate`. | POSIX contributors got false negatives from `doctor`, and a docs-only PR could delete or rename a `task_home` path without failing fast in CI. |

### Guardrails Observed
- **Zero edits to Planner source, Planner tests, or `planner.*` functional anchors** (Section 2 was being modified in parallel). Only the three additive metadata fields (`owner`, `task_home`, `evidence_tier`) were attached to existing `planner.*` JSON entries.
- **Zero edits to 4× sharded backend CI or EC2 release workflows**, and full compliance with [`backend/tests/test_ci_workflow_contract.py`](../../../../backend/tests/test_ci_workflow_contract.py).
- **No `.env` or secret reads** in `doctor`, `validate`, `impact`, or `verify`.

## 2. Design & Implementation Decisions

1. **Self-Documenting 4-Tier Evidence Schema (`harness/harness-lib.mjs`, `harness/feature-map.json`)**
   - Defined `EVIDENCE_TIERS` directly mirroring Section 4's table:
     - `copy_or_narrow_bug` (rank 1)
     - `feature_or_ownership` (rank 2)
     - `planner_behavior` (rank 3)
     - `identity_privacy_or_schema` (rank 4)
   - Updated `validateFeatureMap` to fail closed if any feature omits a non-empty `owner`, references a non-existent or escaping `task_home`, or uses an unknown `evidence_tier`.
   - Added `owner`, `task_home`, and `evidence_tier` to all 11 existing slices and exposed them in `summarizeFeature` (`harness list` and `harness verify`).

2. **PE-10 Registration as `privacy.inference-protection`**
   - Classified under `identity_privacy_or_schema` (`owner: "Preferences & Privacy"`), anchored to landed backend/frontend entrypoints (`probing_defense.py`, `final_validation.py`, `engine.py`, `agents/base.py`, `preferenceContract.js`) and tests (`test_pe10_inference_protection.py`, `pe-v2-slice1-preferences.test.mjs`).
   - Deliberately pointed `task_home` to [`application_docs/tasks/preference-experience-v2/01-core-delivery/README.md`](../../preference-experience-v2/01-core-delivery/README.md) (the real consolidated home on `main` after PR #156) and avoided re-anchoring `planner_agent/` files so zero conflict could arise with `planner.*` slices.

3. **Proportionate `harness impact` Preview**
   - Extended `planImpact` to attach `owner`, `task_home`, and `evidence_tier` to each matched feature, compute `highest_evidence_tier` across matched slices, and emit a deduplicated `required_evidence` checklist.
   - Preserved `checks_run: false` and explicit refusal of `--run` flags so `impact` remains strictly a read-only preview.

4. **Structured `verify --run` Status Reporting**
   - Added pure, unit-testable `evaluateCheckPrerequisite` and `runVerifyChecks` in `harness/harness-lib.mjs`.
   - Every check is classified as `PASSED`, `FAILED`, or `SKIPPED` with explicit reasons (missing executable/`ENOENT`, non-Windows platform skip for Windows-only checks, `--check <id>` filter exclusions, or `--fail-fast` post-failure skips).
   - Prints a dated UTC JSON summary (`run_at`, `feature_id`, `owner`, `task_home`, `evidence_tier`, `summary`, `checks`) and exits non-zero whenever `summary.failed > 0`.

5. **Cross-Platform `doctor` & Fast Docs-Only CI Guard**
   - Added `inspectDoctor` checking both `backend/.venv/Scripts/python.exe` (`backend_venv_windows`) and `backend/.venv/bin/python` (`backend_venv_posix`), plus unified `backend_venv`.
   - Added `Set up Node.js` + `node harness/cli.mjs validate` + `node --test harness/harness-lib.test.mjs` to `documentation-ci` in [`.github/workflows/build-validation.yml`](../../../../.github/workflows/build-validation.yml) before the final Markdown relative-link step (preserving `test_ci_workflow_contract.py`'s exact job set and last-step assertions).

## 3. Delivered File Ledger (PR #161 — `cf15a5d` → `4bc4124`)

| File | Responsibility |
| --- | --- |
| [`harness/feature-map.json`](../../../../harness/feature-map.json) | Added `owner`, `task_home`, `evidence_tier` to all 11 slices + registered 12th slice `privacy.inference-protection`. |
| [`harness/harness-lib.mjs`](../../../../harness/harness-lib.mjs) | `EVIDENCE_TIERS`, metadata validation, proportionate `planImpact`, `runVerifyChecks`, `evaluateCheckPrerequisite`, and cross-platform `inspectDoctor`. |
| [`harness/cli.mjs`](../../../../harness/cli.mjs) | Wired cross-platform `doctor`, proportionate `verify` preview, and dated `PASSED`/`FAILED`/`SKIPPED` `verify --run` output (`--check`, `--fail-fast`). |
| [`harness/harness-lib.test.mjs`](../../../../harness/harness-lib.test.mjs) | Expanded from 9 to 14 unit/CLI tests covering metadata validation, PE-10 impact routing, `PASSED`/`FAILED`/`SKIPPED` logic, POSIX skips, and cross-platform `doctor`. |
| [`.github/workflows/build-validation.yml`](../../../../.github/workflows/build-validation.yml) | Added fast Harness validate + test guard to `documentation-ci` alongside existing `frontend-regression` guard. |
| [`harness/README.md`](../../../../harness/README.md) | Updated documentation for 12 slices, metadata fields, `impact` evidence output, `verify --run` summary, and cross-platform `doctor`. |
| [`application_docs/tasks/architecture-north-star/README.md`](../README.md) | Updated Section 4 status with dated verification links while preserving PR #145 history. |

## 4. Executed Verification Evidence (2026-12-18)

| Command | Status | Executed Result |
| --- | --- | --- |
| `node --test harness/harness-lib.test.mjs` | `EXECUTED-PASS` | **14 passed**, 0 failed |
| `node harness/cli.mjs validate` | `EXECUTED-PASS` | `Harness feature map valid (12 features).` |
| `node harness/cli.mjs list` | `EXECUTED-PASS` | 12 slices emitted with `owner`, `task_home`, `evidence_tier` |
| `node harness/cli.mjs impact backend/app/domain/trips/probing_defense.py docs/unmapped.md` | `EXECUTED-PASS` | Matched `privacy.inference-protection`, `highest_evidence_tier: "identity_privacy_or_schema"`, `unmapped: ["docs/unmapped.md"]`, `checks_run: false` |
| `node harness/cli.mjs verify privacy.inference-protection` | `EXECUTED-PASS` | Previewed ownership, `required_evidence`, and 2 planned checks without executing |
| `node harness/cli.mjs verify privacy.inference-protection --run --check pe10-frontend-copy-contract` | `EXECUTED-PASS` | Dated JSON summary: **1 PASSED** (7 Node tests), **0 FAILED**, **1 SKIPPED** (`pe10-adversarial-postgres` filtered by `--check`) |
| `node harness/cli.mjs doctor` | `EXECUTED-PASS` | `backend_venv: true`, `backend_venv_windows: true`, `backend_venv_posix: false` |
| `node harness/context-audit.mjs self-test` | `EXECUTED-PASS` | **16 passed** |
| `backend/.venv/Scripts/pytest.exe backend/tests/test_ci_workflow_contract.py -q` | `EXECUTED-PASS` | **10 passed** |
| GitHub Actions CI on PR #161 & merge to `main` (`4bc4124`) | `EXECUTED-PASS` | Merged cleanly to `main` |
| Dynamic CI test pruning / PR auto-comment bots / production deployment | `NOT RUN` | Explicitly out of scope for Section 4 |

## 5. Remaining Limitations & Follow-Ups

- **No-secret-read boundary in `verify --run`**: Prerequisite checks detect missing executables and non-Windows platforms without reading `.env` or probing PostgreSQL directly. Database-backed checks still rely on the caller starting local PostgreSQL or filtering with `--check`.
- **Exact-path matching in `impact`**: `planImpact` intentionally matches only declared `entrypoints` and `tests` anchors; unmapped files and indirect consumers still require manual review (and new anchors should be added only when recurring misses justify them).
- **Future North Star priorities**: Sections 1, 2, 3 (P0) and Sections 5, 6, 7 (P1) remain tracked separately in [Architecture North Star](../README.md).
