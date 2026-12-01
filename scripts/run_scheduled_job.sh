#!/bin/bash
# All jobs use the development Compose stack; no production deployment is performed.
set -u
export PATH=/usr/local/bin:/usr/bin:/bin
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
case "${1:-}" in
  scoring) command_args=(score_leads --pending --limit 100 --fail-on-error) ;;
  scoring-retry) command_args=(score_leads --failed --limit 100 --fail-on-error) ;;
  sla) command_args=(check_lead_sla) ;;
  metrics) command_args=(build_daily_metrics) ;;
  maintenance|backup|backup-verify|monitor) command_args=() ;;
  *) echo 'Usage: run_scheduled_job.sh scoring|scoring-retry|sla|metrics|maintenance|backup|backup-verify|monitor' >&2; exit 2 ;;
esac
cd "$PROJECT_DIR" || exit 2
umask 077
mkdir -p .runtime/jobs || exit 2
exec 9>".runtime/${1}.lock"
/usr/bin/flock -n 9 || exit 0
log_file=".runtime/${1}.log"
if [[ -f "$log_file" ]] && (( $(stat -c %s "$log_file") > 5242880 )); then
  mv -- "$log_file" "${log_file}.1"
fi
exec >>"$log_file" 2>&1
date -Is
job="$1"
finish() {
  result=$?
  printf '%s\n' "$result" > ".runtime/jobs/${job}.exit.tmp"
  mv ".runtime/jobs/${job}.exit.tmp" ".runtime/jobs/${job}.exit"
  if (( result == 0 )); then
    date +%s > ".runtime/jobs/${job}.success.tmp"
    mv ".runtime/jobs/${job}.success.tmp" ".runtime/jobs/${job}.success"
  fi
  echo "job=${job} exit_code=${result}"
  exit "$result"
}
trap finish EXIT
case "$job" in
  maintenance)
    docker compose exec -T web python manage.py purge_tracking --apply &&
    docker compose exec -T web python manage.py clear_request_limits &&
    docker compose exec -T web python manage.py clearsessions ;;
  backup) /bin/bash scripts/backup.sh ;;
  backup-verify) /bin/bash scripts/verify_backup.sh ;;
  monitor) docker compose exec -T web python scripts/monitor_jobs.py ;;
  *) docker compose exec -T web python manage.py "${command_args[@]}" ;;
esac
