#!/bin/sh
# Daily PostgreSQL backup for the self-hosted Postgres in
# docker-compose.prod.yml (the db-backup service). NOT needed on AWS RDS —
# RDS takes automated daily snapshots itself (DEPLOYMENT_AWS.md).
#
# Writes a pg_dump custom-format file per day to $BACKUP_DIR and keeps the
# last $BACKUP_KEEP_DAYS days. The folder is a Docker volume on the
# server's disk: also copy it off the machine (S3 sync, or EBS snapshots
# of the volume) so losing the server doesn't lose the backups.
#
# Restore one:  pg_restore --clean --if-exists -d housing_prod <file>.dump
#
# Env: PGHOST PGUSER PGPASSWORD PGDATABASE (standard libpq), BACKUP_AT
# (HH:MM, in TZ — compose sets TZ=Asia/Kolkata), BACKUP_DIR (/backups),
# BACKUP_KEEP_DAYS (14), BACKUP_ONCE (1 = take one backup and exit).
set -eu

BACKUP_DIR="${BACKUP_DIR:-/backups}"
BACKUP_AT="${BACKUP_AT:-02:00}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
mkdir -p "$BACKUP_DIR"

backup() {
    stamp="$(date +%Y%m%d-%H%M)"
    file="$BACKUP_DIR/${PGDATABASE}-${stamp}.dump"
    echo "[db-backup] $(date) dumping ${PGDATABASE} -> ${file}"
    # Write to .tmp first: a half-written file never looks like a backup.
    pg_dump --format=custom --no-owner --file="${file}.tmp" "$PGDATABASE"
    mv "${file}.tmp" "$file"
    # A backup that can't be read back is not a backup.
    pg_restore --list "$file" > /dev/null
    echo "[db-backup] ok: $(du -h "$file" | cut -f1)"
    find "$BACKUP_DIR" -name "${PGDATABASE}-*.dump" -mtime +"$KEEP_DAYS" -print -delete
    find "$BACKUP_DIR" -name "*.dump.tmp" -mmin +60 -delete
}

if [ "${BACKUP_ONCE:-0}" = "1" ]; then
    backup
    exit 0
fi

# First start: take one now if there is none from today yet.
if ! ls "$BACKUP_DIR/${PGDATABASE}-$(date +%Y%m%d)-"*.dump > /dev/null 2>&1; then
    backup || echo "[db-backup] FAILED (will retry at $BACKUP_AT)"
fi

while true; do
    now="$(date +%s)"
    next="$(date -d "today $BACKUP_AT" +%s)"
    [ "$next" -le "$now" ] && next="$(date -d "tomorrow $BACKUP_AT" +%s)"
    echo "[db-backup] next backup at $(date -d "@$next")"
    sleep $((next - now))
    backup || echo "[db-backup] FAILED — check the database and disk space"
done
