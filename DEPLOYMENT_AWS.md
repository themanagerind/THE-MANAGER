# Deploying THE MANAGER on AWS

For the developer doing the production deployment. The AWS layout
(single EC2 vs ECS, self-hosted Postgres vs RDS) is your call. Both
layouts below use the same two images (`backend/Dockerfile`,
`frontend/Dockerfile`), and nothing in the code is tied to one of them.

> Status: the images, `docker-compose.prod.yml` and the scripts below were
> checked piece by piece in a sandbox:
> - `nginx -t` on the rendered config
> - `docker compose config`
> - the daily jobs against a real database
> - a backup taken and restored
> - the proxy/health-check behaviour in tests
>
> A full `docker build` and a real AWS deploy have **not** been run.
> Watch the first build and the first deploy closely.

---

## 1. What runs

| Piece | What it is | Port |
|---|---|---|
| **frontend** | nginx serving the built PWA; proxies `/api/` to the backend on the same origin | 80 |
| **backend** | FastAPI (uvicorn, `WORKERS` processes); runs migrations on start unless `AUTO_MIGRATE=false` | 8000 |
| **PostgreSQL 16** | main database | 5432 |
| **Redis 7** | OTPs, rate limits, token blocklist | 6379 |
| **daily jobs** | `python -m scripts.daily_jobs` (backend image), once a day: overdue reminders, 120-day purge of deleted accounts (Privacy Policy promise), unused payment-photo cleanup | none |
| **db backups** | only when Postgres is self-hosted; RDS backs itself up | none |

The browser only ever talks to **one origin** (`https://app.yourdomain`).
nginx forwards `/api/` to the backend, so the backend never needs a public
address.

---

## 2. Pick a layout

### A. One EC2 server + Docker Compose (simplest)

- Use `docker-compose.prod.yml` as is. It already includes `scheduler`
  (daily jobs) and `db-backup`.
- To use **RDS** instead of the `postgres` container:
  1. Delete the `postgres` and `db-backup` services.
  2. Point `DATABASE_URL` (backend and scheduler) at RDS.
- To use **ElastiCache** instead of the `redis` container: delete that
  service and point `REDIS_URL` at ElastiCache.
- Put an **ALB** with an ACM certificate in front, forwarding HTTPS to
  port 80 on the instance. Alternatively, terminate TLS on the instance
  yourself.
- Uploads live in the `backend_uploads` Docker volume on the instance's
  EBS disk. Snapshot that EBS volume, e.g. with AWS Data Lifecycle Manager.

Always pass the env file to Compose. Without it the `${...}` values,
including `POSTGRES_PASSWORD`, come out blank:

```bash
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --build
```

### B. ECS Fargate + RDS + ElastiCache + EFS (managed, scales)

| Piece | ECS setup |
|---|---|
| frontend | ECS service; set env `BACKEND_UPSTREAM_URL` to the backend's internal name (Service Connect / Cloud Map, e.g. `http://backend:8000`) |
| backend | ECS service, private subnets, **EFS volume mounted at `/app/uploads`** (Fargate disk is wiped on every restart, and every task must see the same files) |
| database | RDS PostgreSQL 16; `DATABASE_URL=postgresql+asyncpg://USER:PASS@HOST:5432/DB?ssl=require` |
| Redis | ElastiCache Redis 7; `REDIS_URL=redis://HOST:6379/0` (`rediss://` if in-transit encryption is on) |
| migrations | with 2+ backend tasks: `AUTO_MIGRATE=false`, and run a one-off task with command `alembic upgrade head` before each deploy |
| daily jobs | **EventBridge Scheduler** → ECS RunTask on the backend task definition, command `["python","-m","scripts.daily_jobs"]`, schedule `cron(0 21 * * ? *)` (21:00 UTC = 02:30 IST). Same EFS mount (the photo cleanup reads `/app/uploads`). A non-zero exit means a job failed; alarm on it. |
| backups | RDS automated backups (retention ≥ 7 days), optionally cross-region snapshot copy. Do **not** run `db-backup`. |
| logs | `awslogs` log driver → CloudWatch Logs |

---

## 3. Load balancer and network: must-dos

1. **Health checks**
   - Target group for frontend: path `/` (nginx).
   - For the backend (if it has its own target group or ECS health
     check): `/health/ready`. It checks the DB and Redis too.
   - `/health` and `/health/ready` accept any Host header, because the
     ALB probes by IP. Every other path only accepts the hostnames in
     `CORS_ORIGINS`.
2. **Real client IP**
   - The backend trusts `X-Forwarded-For` only from private-network
     proxies (`FORWARDED_ALLOW_IPS`, default
     `10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.1`). That covers
     the ALB and nginx inside a VPC.
   - You may narrow it to your VPC CIDR. **Never set it to `*`**:
     uvicorn would then trust an address the user can fake, and the
     per-IP OTP/signup rate limits and the audit log would be fooled.
3. **HTTPS scheme**
   - nginx passes the ALB's `X-Forwarded-Proto: https` through to the
     backend instead of overwriting it with `http`.
4. **Security groups**
   - ALB: only the ALB is public, on 443 (redirect 80 → 443).
   - frontend: accepts traffic only from the ALB.
   - backend: accepts traffic only from the frontend (and the ALB, if it
     health-checks the backend directly).
   - RDS / ElastiCache: accept traffic only from backend and daily jobs.
5. **Same origin**
   - Serve the app and `/api` from the same hostname, as nginx already
     does. `CORS_ORIGINS` must be exactly that origin, e.g.
     `https://app.yourdomain`.
   - The backend's Host check is built from it. An API on a separate
     hostname would be refused unless it is also listed there.

---

## 4. Configuration

Copy `.env.prod.example` and fill it in. Each entry has a comment.

On ECS, keep the secrets in **SSM Parameter Store or Secrets Manager**
and reference them from the task definition, never in plain env.

The secrets are:

- `JWT_SECRET_KEY`
- `POSTGRES_PASSWORD` / the password inside `DATABASE_URL`
- `TWILIO_AUTH_TOKEN`
- `RAZORPAY_KEY_SECRET`
- `ECOM_STORE_API_KEY`
- `WEB_PUSH_VAPID_PRIVATE_KEY`

`ENVIRONMENT=production` **refuses to start** unless:

- Twilio is configured,
- `SHOW_OTP_ON_SCREEN=false`, and
- `CORS_ORIGINS` is set.

This is deliberate (`Settings._refuse_insecure_production_config`).

**Frontend build args** (baked into the JS at build time, not read at
runtime):

- `VITE_WEB_PUSH_VAPID_PUBLIC_KEY`: the same value as the backend's
  `WEB_PUSH_VAPID_PUBLIC_KEY`.
- `VITE_SHOWCASE_BASE_URL`

Pass them as `--build-arg` (e.g. in CodeBuild). Compose passes them from
`.env.prod`.

**Push keys**: generate them once with
`python -m scripts.generate_vapid_keys` (from `backend/`). Never rotate
them; a new pair breaks every phone's push subscription.

Other settings:

- `WORKERS`: uvicorn processes per backend container (default 4).
- `DAILY_JOBS_AT`: time for the Compose `scheduler`, India time (default
  `02:30`).
- `BACKUP_AT` / `BACKUP_KEEP_DAYS`: settings for Compose `db-backup`
  (defaults `02:00` / 14).

---

## 5. Backups and restore

- **RDS**:
  - Set automated backup retention to at least 7 days and turn on
    deletion protection.
  - Restore = "Restore to point in time" into a new instance, then point
    `DATABASE_URL` at it.
- **Self-hosted (Compose)**: `db-backup` writes
  `housing_prod-YYYYMMDD-HHMM.dump` daily to the `db_backups` volume and
  checks each file with `pg_restore --list`.
  - Copy that volume off the server, e.g. an hourly
    `aws s3 sync /var/lib/docker/volumes/<project>_db_backups/_data s3://<bucket>/db/`
    on the host with an instance role. Otherwise losing the server loses
    the backups.
  - Restore with:
    ```bash
    pg_restore --clean --if-exists --no-owner -d housing_prod housing_prod-YYYYMMDD-HHMM.dump
    ```
- **Uploads** (payment / bill photos):
  - EC2: back up the EBS volume.
  - ECS: back up EFS with AWS Backup.

---

## 6. Audit trail

Admins see **Audit log** for their own society. The Platform Owner sees
every society, with IP addresses.

The `audit_logs` table is append-only: a database trigger refuses
UPDATE/DELETE, including from the app's own DB user. For extra safety,
the app's DB role can be given only INSERT/SELECT on that table.

Rows are written by the backend after each response. If the database is
briefly unreachable, the action still succeeds and the failure is logged
(`app.audit` logger). Alarm on that log line in CloudWatch.

---

## 7. Go-live checklist (Gate 0)

- [ ] DNS for the app hostname → ALB; ACM certificate issued and attached
- [ ] `https://app.yourdomain/health/ready` through the ALB returns `{"status":"ready"}`
- [ ] Login with a real SMS OTP (Twilio) works from a phone
- [ ] A failed OTP shows up in **Audit log** with the user's real IP on the Platform Owner view (not the ALB's)
- [ ] Payment photo upload, then a backend restart / new task: the photo still opens (uploads are on EBS/EFS)
- [ ] Daily jobs ran once (scheduler logs, or the EventBridge run succeeded)
- [ ] A backup exists and one restore was tried on a scratch database
- [ ] Push notification arrives on a phone (needs HTTPS + VAPID keys + `VITE_WEB_PUSH_VAPID_PUBLIC_KEY` build arg)
