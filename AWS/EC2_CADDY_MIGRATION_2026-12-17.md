# Single-EC2 + Caddy Migration & Standby Runbook (2026-12-17)

Date: 2026-12-17  
Region: `us-east-1`  
Account: `448678332746`  
Status: **Live & verified over HTTPS (`https://app.cadensy.top`) · DNS cutover completed on 2026-12-17**

## Summary of Changes

To reduce recurring pre-launch AWS spend without modifying or migrating the private PostgreSQL database, Owner authorized the following changes on 2026-12-17:

1. **Provisioned single-host EC2 + Caddy runtime (`t3.small`)** in the existing application VPC (`vpc-0d1a573d0e3c80907`) to replace the Application Load Balancer and both ECS Fargate services.
2. **Verified live HTTP endpoints** before retiring old compute:
   - `http://3.230.124.156/api/health` → `200 OK` (`{"ok":true}`)
   - `http://3.230.124.156/` → `200 OK`
   - `http://3.230.124.156/trip-app/index.html` → `200 OK`
3. **Retired legacy ALB & ECS services**:
   - Deleted ALB `tripsync-backend-alb` and target groups `tripsync-backend-tg`, `tripsync-frontend-tg` (and released both ALB Public IPv4 addresses).
   - Deleted ECS services `tripsync-frontend-service` and `tripsync-backend-service` (0 running tasks).
4. **Cleaned up RDS snapshots**:
   - Deleted manual snapshots `cadensy-prod-pre-v040-20261210` and `cadensy-v2-gatem-preflight-20261210-1710`.
   - Reduced automated backup retention on `tripsync-postgres-pr06b-prod-20261020-01` from `7` days to `1` day.
5. **Completed Aliyun DNS cutover & live HTTPS verification (2026-12-17)**:
   - Updated `app.cadensy.top` `A` record to `3.230.124.156` (verified via local DNS and `1.1.1.1`).
   - Started EC2 `i-09941dadfacc81c30` (`running`) and RDS `tripsync-postgres-pr06b-prod-20261020-01` (`available`).
   - Verified Caddy automatic **Let's Encrypt** TLS certificate issuance for `app.cadensy.top` (issuer `Let's Encrypt YE2`, valid until `2027-03-18`, auto-renewed by Caddy).
   - Verified HTTP → HTTPS redirect (`http://app.cadensy.top/` → `308` → `https://app.cadensy.top/`).
   - Verified live HTTPS routes:
     - `https://app.cadensy.top/api/health` → `200 OK` (`{"ok":true}`)
     - `https://app.cadensy.top/` → `200 OK`
     - `https://app.cadensy.top/login` → `200 OK`
     - `https://app.cadensy.top/trip-app/index.html` → `200 OK`

## Current Resource Inventory

| Resource | Identifier / Value | Notes |
| --- | --- | --- |
| EC2 Host | `i-09941dadfacc81c30` (`cadensy-prod-ec2`) | `t3.small` (`x86_64`, 2 vCPU, 2 GB RAM), AL2023, 20 GB encrypted `gp3`, 2 GB swap, IMDSv2 required |
| Elastic IP | `3.230.124.156` (`eipalloc-081c8b461c8926012`) | Attached to `i-09941dadfacc81c30` |
| VPC / Subnet | `vpc-0d1a573d0e3c80907` / `subnet-0f835ee211b0b2a45` | Same VPC as private RDS |
| EC2 Security Group | `sg-02e484dc8e0266746` (`cadensy-ec2-web-sg`) | Inbound TCP `80`, `443` only; no SSH port `22` exposed |
| EC2 IAM Role / Profile | `cadensy-ec2-host-role` / `cadensy-ec2-host-profile` | `AmazonSSMManagedInstanceCore`, `AmazonEC2ContainerRegistryReadOnly`, least-privilege read on `/tripsync/backend/prod/*` |
| RDS Instance | `tripsync-postgres-pr06b-prod-20261020-01` | Private `db.t4g.micro`, PostgreSQL 18.3, 20 GB `gp3`, 1-day automated backups, KMS-encrypted (`82952d7c-8a33-4d3e-b4cd-00ee6c1ebb71`), SG `sg-0bc74bd5a6f5c2728` allows TCP `5432` from `sg-02e484dc8e0266746` |
| ECR Repositories | `tripsync-backend`, `tripsync-frontend` | Retained; pulled directly by EC2 host |
| Runtime Secrets | SSM Parameter Store `/tripsync/backend/prod/*` | Fetched at deploy time into root-only `0600` `/opt/cadensy/.env.secrets` |

## On-Host Stack (`/opt/cadensy`)

- `docker-compose.yml`: runs `caddy:2-alpine` (`80`/`443`), `backend` (`8000`), and `frontend` (`3000`) with `restart: unless-stopped` and capped `json-file` logs (`10m` × `3`).
- `Caddyfile`: routes `/api/*` → `backend:8000` and all other paths → `frontend:3000`. Configured for both `http://3.230.124.156` and `app.cadensy.top` (automatic Let's Encrypt HTTPS once DNS resolves to `3.230.124.156`).
- `deploy.sh`: refreshes `/opt/cadensy/.env.secrets` from SSM Parameter Store, logs in to ECR, pulls images, and runs `docker compose up -d --remove-orphans`.

## Estimated Monthly Cost Impact (Pre-Tax, `us-east-1`)

| State | Estimated Monthly Pre-Tax | Notes |
| --- | ---: | --- |
| Previous baseline (On-Demand Fargate + ALB + RDS) | ~$64.62/mo | Nov 2026 actual billed total was $90.65 incl. tax ($78.82 pre-tax) |
| Active single-EC2 `t3.small` + Caddy + RDS | ~$36.00/mo | EC2 $15.18 + EBS $1.60 + EIP $3.65 + RDS $13.98 + KMS $1.00 + ECR $0.59 |
| Standby (EC2 + RDS stopped) | ~$9.14/mo (~$0.30/day) | EBS $1.60 + EIP $3.65 + RDS storage $2.30 + KMS $1.00 + ECR $0.59 |

> Note: AWS automatically restarts a stopped RDS instance after 7 consecutive days. Re-stop RDS if remaining in extended standby.

## Operational Runbook

### 1. DNS Cutover (Aliyun DNS — Completed 2026-12-17)

`app.cadensy.top` in Aliyun DNS now resolves via an `A` record to `3.230.124.156` (replacing the legacy ALB `CNAME`), and Caddy automatically manages the Let's Encrypt certificate for `https://app.cadensy.top`.

### 2. Start Stack

```powershell
aws rds start-db-instance --db-instance-identifier tripsync-postgres-pr06b-prod-20261020-01 --region us-east-1
aws ec2 start-instances --instance-ids i-09941dadfacc81c30 --region us-east-1
```

Wait 1–2 minutes for RDS to become `available` and Docker containers to auto-start, then verify:

- `https://app.cadensy.top/api/health` → `{"ok":true}`
- `https://app.cadensy.top/` → `200 OK`

### 3. Stop Stack (Standby)

```powershell
aws ec2 stop-instances --instance-ids i-09941dadfacc81c30 --region us-east-1
aws rds stop-db-instance --db-instance-identifier tripsync-postgres-pr06b-prod-20261020-01 --region us-east-1
```

### 4. Redeploy / Refresh Images & Secrets via SSM

```powershell
aws ssm send-command --region us-east-1 --instance-ids i-09941dadfacc81c30 --document-name AWS-RunShellScript --parameters 'commands=["/opt/cadensy/deploy.sh"]'
```
