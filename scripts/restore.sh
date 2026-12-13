#!/usr/bin/env bash
# Restores a backup into an EMPTY database. Usage: TARGET_DATABASE_URL=postgresql://... scripts/restore.sh backups/file.dump --yes
set -euo pipefail
: "${TARGET_DATABASE_URL:?Set TARGET_DATABASE_URL to the (empty) database to restore into}"
file="${1:?Give the backup file}"; [ "${2:-}" = "--yes" ] || { echo "Add --yes to confirm. This writes into: ${TARGET_DATABASE_URL%%@*}@..."; exit 1; }
existing=$(psql "$TARGET_DATABASE_URL" -Atc "select count(*) from information_schema.tables where table_schema='public'")
[ "$existing" = "0" ] || { echo "Refusing: the target database already has $existing tables. Restore into an empty database."; exit 1; }
pg_restore --no-owner --no-privileges --exit-on-error -d "$TARGET_DATABASE_URL" "$file"
echo "Restore finished. Start the app against this database and check the dashboard."
