#!/bin/bash
# Restore only into a newly created, disposable database, never into POSTGRES_DB.
set -euo pipefail
export PATH=/usr/local/bin:/usr/bin:/bin
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"
umask 077
mkdir -p .runtime/backups
exec 8>.runtime/backup-storage.lock
flock -n 8 || { echo 'Another backup or restore check is running.' >&2; exit 1; }
backup_dir="${1:-}"
if [[ -z "$backup_dir" ]]; then
  backup_dir="$(find .runtime/backups -mindepth 2 -maxdepth 2 -name COMPLETE -printf '%h\n' | sort | tail -n 1)"
fi
[[ -n "$backup_dir" && -f "$backup_dir/COMPLETE" ]] || { echo 'No complete backup found.' >&2; exit 1; }
(cd "$backup_dir" && sha256sum --check SHA256SUMS)
tar -tzf "$backup_dir/media.tar.gz" >/dev/null
restore_db="lider_restore_$(date +%s)_$$"
created=0
cleanup() {
  result=$?
  if (( created )); then
    docker compose exec -T db sh -c 'dropdb --username="$POSTGRES_USER" -- "$1"' sh "$restore_db" || result=1
  fi
  exit "$result"
}
trap cleanup EXIT
docker compose exec -T db sh -c 'createdb --username="$POSTGRES_USER" --template=template0 -- "$1"' sh "$restore_db"
created=1
docker compose exec -T db sh -c 'pg_restore --username="$POSTGRES_USER" --dbname="$1" --no-owner --no-privileges --exit-on-error' sh "$restore_db" < "$backup_dir/database.dump"
docker compose exec -T db sh -c 'psql --username="$POSTGRES_USER" --dbname="$1" --set=ON_ERROR_STOP=1 --command="SELECT count(*) AS applied_migrations FROM django_migrations;"' sh "$restore_db"
echo "Restore verified in a disposable database: $backup_dir"
