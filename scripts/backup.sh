#!/bin/bash
# PostgreSQL logical dump plus uploaded media. Files stay private to the operator.
set -euo pipefail
export PATH=/usr/local/bin:/usr/bin:/bin
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"
umask 077
mkdir -p .runtime/backups
exec 8>.runtime/backup-storage.lock
flock -n 8 || { echo 'Another backup or restore check is running.' >&2; exit 1; }
backup_dir=".runtime/backups/$(date -u +%Y%m%dT%H%M%SZ)-$$"
mkdir "$backup_dir"
# An incomplete directory has no COMPLETE marker and is never selected for restore.
docker compose exec -T db sh -c 'pg_dump --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --format=custom --no-owner --no-privileges' > "$backup_dir/database.dump"
tar -czf "$backup_dir/media.tar.gz" -C "$PROJECT_DIR" media
(cd "$backup_dir" && sha256sum database.dump media.tar.gz > SHA256SUMS)
touch "$backup_dir/COMPLETE"
echo "Backup created: $backup_dir"
