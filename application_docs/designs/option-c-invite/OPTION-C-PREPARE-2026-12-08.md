# Option C Phase C — Prepare Record

Status: **EXECUTED-PASS** (Prepare Steps 4.0–4.5 and Step 5)
Date: 2026-12-08 (America/Chicago)
Scope: AWS preparation only; no Release activity was authorized or executed.

This record supplements the rev5.5 design and implementation addendum. Those documents remain historical design evidence and are not rewritten to reflect runtime state.

## Preconditions

The previously completed Prepare Steps 1–3 were reused without rerunning them:

- Account: `448678332746`; Region: `us-east-1`; Cluster: `tripsync-cluster`.
- Backend service: `tripsync-backend:34`, ACTIVE, desired/running `1/1`.
- Frontend service: `tripsync-frontend:21`, ACTIVE, desired/running `1/1`.
- PostgreSQL: `18.3`; Alembic: `c8e1d4a90b27`.
- Option C objects present: `false`; B.0-a verdict: `GO`.
- `DISABLE_SCHEDULER=1`; no additional EventBridge Scheduler, EventBridge Rule, or Lambda writer was observed.

## Step 4.0 — Preflight

**EXECUTED-PASS**

- The active identity was IAM user `github-actions-deploy`; it was verified by permission simulation rather than trusted by name.
- Required operations were allowed: `ssm:PutParameter`, `iam:PutRolePolicy`, `iam:GetRolePolicy`, `ecs:RegisterTaskDefinition`, `ecs:RunTask`, and `iam:PassRole`.
- Target parameter `/tripsync/backend/prod/invite-hmac-keyring` did not exist.
- Inline policy name `CadensyInviteHmacRead` was not present on `tripsync-ecs-execution-role`.
- The existing comparable SecureString uses AWS-managed `alias/aws/ssm`; no customer-managed KMS key was involved.
- `tripsync-backend:34` was still the latest task definition and remained the service revision.

## Step 4.1 — SSM keyring

**EXECUTED-PASS**

Created the following parameter without printing or storing its value:

- Name: `/tripsync/backend/prod/invite-hmac-keyring`
- Type: `SecureString`
- Version: `1`
- Keyring validation: `v=1`, `active_key_id=1`, one key, active key length `32` bytes.
- The temporary key file was deleted immediately after the write.

## Step 4.2 — Execution-role policy

**EXECUTED-PASS**

Added inline policy `CadensyInviteHmacRead` to `tripsync-ecs-execution-role`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReadInviteHmacKeyring",
      "Effect": "Allow",
      "Action": "ssm:GetParameters",
      "Resource": "arn:aws:ssm:us-east-1:448678332746:parameter/tripsync/backend/prod/invite-hmac-keyring"
    }
  ]
}
```

The policy contains no wildcard and no additional KMS permission.

## Step 4.3 — Task Definition registration

**EXECUTED-PASS**

Registered:

```text
arn:aws:ecs:us-east-1:448678332746:task-definition/tripsync-backend:35
```

The registration comparison verified that the only change from `:34` is the following ECS secret reference:

```text
Name: CADENSY_INVITE_HMAC_KEY
ValueFrom: arn:aws:ssm:us-east-1:448678332746:parameter/tripsync/backend/prod/invite-hmac-keyring
```

The image, CPU (`256`), memory (`512`), `awsvpc` networking, execution role, task role, environment, and existing secret references were preserved.

## Step 4.4 — Registration verification

**EXECUTED-PASS**

- Task Definition `:35`: `ACTIVE`, revision `35`.
- `DISABLE_SCHEDULER` remains `1`.
- Backend service remains on `tripsync-backend:34`, desired/running `1/1`.
- Frontend service remains on `tripsync-frontend:21`, desired/running `1/1`.
- Neither ECS service was updated or redeployed.

## Step 4.5 — Secret-injection verification

**EXECUTED-PASS**

One short-lived Fargate task was run with `tripsync-backend:35`:

```text
arn:aws:ecs:us-east-1:448678332746:task/tripsync-cluster/9fd159d9308f409385794f5fe1b878ce
```

- Exit Code: `0`
- Filtered log evidence: `HMAC_ENV_OK 1 1 1`
- The override ran the inspection command only; it did not start the normal Backend application or connect to PostgreSQL.

## AWS changes and boundaries

Created or registered:

1. One SSM SecureString parameter, version 1.
2. One scoped IAM inline policy.
3. One inactive-from-service but `ACTIVE` ECS Task Definition revision (`:35`).
4. One stopped verification Fargate task.

Not executed: ECS Service update, deployment, database migration, database write, ALB change, Scheduler change, image publication, GitHub workflow change, or Release Runbook.

No secret value, credential, token, or raw user data is recorded in this document.

## Evidence and next boundary

Local evidence was retained outside the repository under `C:\Users\zdxzh\cadensy-prepare`. The repository record intentionally stores only non-sensitive metadata and aggregate verification results.

Prepare is complete with **PASS**. The next action, if authorized, is the separate Release phase; this document does not grant that authorization.
