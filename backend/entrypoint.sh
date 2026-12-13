#!/bin/sh
set -e

# Apply database migrations on startup unless AUTO_MIGRATE is set to false.
# With more than one backend container (e.g. several ECS tasks) set
# AUTO_MIGRATE=false and run `alembic upgrade head` once as a one-off task
# before each deploy instead, so two containers never migrate at once.
if [ "$AUTO_MIGRATE" != "false" ]; then
    echo "[startup] Checking and applying database migrations..."
    alembic upgrade head
    echo "[startup] Migrations applied successfully."
fi

# Automatically seed Platform Owner if SEED_PLATFORM_OWNER_MOBILE is defined
if [ -n "$SEED_PLATFORM_OWNER_MOBILE" ]; then
    echo "[startup] Seeding Platform Owner account for mobile: $SEED_PLATFORM_OWNER_MOBILE..."
    python -m scripts.seed_platform_owner --mobile "$SEED_PLATFORM_OWNER_MOBILE" --name "${SEED_PLATFORM_OWNER_NAME:-Platform Owner}" || true
fi

# Real client IP behind nginx / an AWS load balancer: trust X-Forwarded-For
# only from proxies on a private network (Docker, an AWS VPC). Uvicorn then
# takes the right-most address that is NOT one of those proxies — the real
# user — so OTP/signup rate limits and the audit log see each user, not the
# load balancer. Never set this to "*": uvicorn would then believe the
# left-most address, which the user can fake. Narrow it to your VPC CIDR
# if you like (DEPLOYMENT_AWS.md).
FORWARDED_ALLOW_IPS="${FORWARDED_ALLOW_IPS:-10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.1}"

echo "[startup] Starting FastAPI Uvicorn server on port ${PORT:-8000}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers "${WORKERS:-4}" \
    --proxy-headers --forwarded-allow-ips "$FORWARDED_ALLOW_IPS"
