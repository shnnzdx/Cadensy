# Frontend Experience Upgrade — Frontend-Only Production Release Record

Status: Deployed (`DEPLOYED` — Frontend-only)  
Date: 2026-12-11 (UTC)  
Production URL: https://app.cadensy.top  
AWS Region / Cluster: `us-east-1` / `tripsync-cluster`

## 1. Release Provenance

| Field | Value |
| --- | --- |
| Scope | Frontend-only (`component=frontend`, `schema_mode=none`); PR [#95](https://github.com/shnnzdx/Cadensy/pull/95) + PR [#96](https://github.com/shnnzdx/Cadensy/pull/96) |
| Release Source SHA | `738bc9bb6775a7a2589bc6361a038c7721556671` (PR #96 merge commit; docs-only PR #97 `0253a63c...` excluded from artifact provenance) |
| Matching `main` CI Run | [48843917429](https://github.com/shnnzdx/Cadensy/actions/runs/48843917429) (`event=push`, `conclusion=success`, 6/6 jobs passed, none skipped) |
| Artifact Workflow Run | [48848432960](https://github.com/shnnzdx/Cadensy/actions/runs/48848432960) (`artifact-frontend-images.yml`, `Main` approved, `success`) |
| Actual Frontend Image Digest | `sha256:be319b14df75640616c4586f203542fbc5acd70545593496b5263cb4660f5d70` |
| ECR Tags | `738bc9bb6775a7a2589bc6361a038c7721556671`, `keep-candidate-738bc9bb6775a7a2589bc6361a038c7721556671` (`5/20` `keep-*` digests used) |
| Release Workflow Run | [48849773208](https://github.com/shnnzdx/Cadensy/actions/runs/48849773208) (`release-daily-v040.yml`, `Main` approved, `success`; backend/schema job `skipped`) |
| Git Release Tag | None created (`v0.4.0` preserved untouched; `v0.4.1` suggested for Owner confirmation) |

## 2. ECS & Backend Unchanged Verification (`VERIFIED`)

| Component | Previous (Rollback Baseline) | Active Post-Deploy | Status |
| --- | --- | --- | --- |
| Frontend (`tripsync-frontend-service`) | `arn:aws:ecs:us-east-1:448678332746:task-definition/tripsync-frontend:24` (`sha256:8302556b7895319b4bd8ac1fa8e68901a4ce0eeaca1c9e334d7c3d7ff4cea5d9`, protected by `keep-candidate-d3283440f3520754f3613e2f058b8643f9d2e4c3`) | `arn:aws:ecs:us-east-1:448678332746:task-definition/tripsync-frontend:25` (`sha256:be319b14df75640616c4586f203542fbc5acd70545593496b5263cb4660f5d70`) | `ACTIVE`, `1/1`, `PRIMARY`, `rolloutState=COMPLETED`, ALB `healthy` (`10.42.1.219:3000`) |
| Backend (`tripsync-backend-service`) | `arn:aws:ecs:us-east-1:448678332746:task-definition/tripsync-backend:44` (`sha256:18da323cd7a3b409ed9bd5f85710de3b4faa384849c3f81d609ed0d4c7bb4d8d`) | **Unchanged** (`tripsync-backend:44`, same digest, running since `2026-12-10T21:44:59-06:00`, V040 runtime profile intact) | `ACTIVE`, `1/1`, `PRIMARY`, `rolloutState=COMPLETED`, ALB `healthy` (`10.42.2.249:8000`) |

## 3. Production Smoke & Observation

- **HTTPS Endpoint Checks (`EXECUTED-PASS`):**
  - `https://app.cadensy.top/` → HTTP 200
  - `https://app.cadensy.top/login` → HTTP 200
  - `https://app.cadensy.top/trip` → HTTP 200
  - `https://app.cadensy.top/trip-app/index.html` → HTTP 200 (loads `DM Sans` + `Instrument Serif` + `/trip-app/assets/index-DmH88mhr.js` + `/trip-app/assets/index-ra3x6I80.css`)
  - `https://app.cadensy.top/trip-app/embed-manifest.json` → HTTP 200 (`syncedAt: 2026-12-11T18:35:07.482Z`)
  - `https://app.cadensy.top/trip-app/assets/index-DmH88mhr.js` → HTTP 200 (`595560 bytes`)
  - `https://app.cadensy.top/trip-app/assets/index-ra3x6I80.css` → HTTP 200 (`292154 bytes`)
  - `https://app.cadensy.top/api/health` → HTTP 200 (`{"ok":true}`)
- **Public Production Browser E2E (`EXECUTED-PASS`):**
  - Workflow: `operation-public-production-e2e.yml` run [48853885738](https://github.com/shnnzdx/Cadensy/actions/runs/48853885738) — **PASS** (1m13s)
  - Screenshot artifact: `aws-public-e2e-screenshots` (ID `16560305620`, `3,806,433` bytes)
  - Scope caveat: Covers anonymous public pages and `/trip` entry only; does not prove authenticated 7-page production business flows.
- **CloudWatch & ECS Observation (`VERIFIED`):**
  - `/ecs/tripsync-frontend`: clean startup (`[vinext] Production server running at http://0.0.0.0:3000`), 0 task restarts, `HEALTHY`, `256 CPU / 512 MB`.
  - `/ecs/tripsync-backend`: continuous `200 OK` on `/api/health`, 0 5xx errors.
- **Authenticated Production Visual Acceptance:** **`NOT RUN`** (no dedicated authorized production test account provided; no data mutations or live AI calls performed).

## 4. Rollback Baseline & Remaining Limitations

- **Frontend Rollback Baseline:** `tripsync-frontend:24` (`sha256:8302556b7895319b4bd8ac1fa8e68901a4ce0eeaca1c9e334d7c3d7ff4cea5d9`, `keep-candidate-d3283440f3520754f3613e2f058b8643f9d2e4c3`) verified available in ECR `tripsync-frontend`.
- **Remaining Limitations (`NOT RUN`):** Authenticated production visual acceptance across the 7 logged-in pages, live paid AI provider calls, legacy `final.css` `!important` retirement, and public marketing page redesign.
