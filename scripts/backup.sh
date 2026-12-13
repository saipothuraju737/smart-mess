#!/usr/bin/env bash
# Saves the whole database to one file. Usage: DATABASE_URL=postgresql://... scripts/backup.sh [folder]
set -euo pipefail
: "${DATABASE_URL:?Set DATABASE_URL to the database you want to back up}"
dir="${1:-backups}"; mkdir -p "$dir"
file="$dir/smartmess-$(date +%Y-%m-%d-%H%M%S).dump"
umask 077                                   # the file contains student data: readable by you only
pg_dump --format=custom --no-owner --no-privileges "$DATABASE_URL" > "$file"
echo "Backup written to $file ($(du -h "$file" | cut -f1)). Keep copies somewhere other than this machine."
