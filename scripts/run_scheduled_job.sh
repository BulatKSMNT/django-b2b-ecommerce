#!/bin/bash
# cron and manual invocations share the same lock. Logs contain no credentials.
set -u
export PATH=/usr/local/bin:/usr/bin:/bin
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
case "${1:-}" in
  scoring) command_name=score_leads; command_args=(--pending --limit 100 --fail-on-error) ;;
  sla) command_name=check_lead_sla; command_args=() ;;
  *) echo 'Usage: run_scheduled_job.sh scoring|sla' >&2; exit 2 ;;
esac
cd "$PROJECT_DIR" || exit 2
umask 077
mkdir -p .runtime || exit 2
exec 9>".runtime/${1}.lock"
/usr/bin/flock -n 9 || exit 0
log_file=".runtime/${1}.log"
# Keep one bounded previous log, without requiring another scheduler/dependency.
if [[ -f "$log_file" ]] && (( $(stat -c %s "$log_file") > 5242880 )); then
  mv -- "$log_file" "${log_file}.1"
fi
exec >>"$log_file" 2>&1
date -Is
docker compose exec -T web python manage.py "$command_name" "${command_args[@]}"
result=$?
echo "job=${1} exit_code=${result}"
exit "$result"
