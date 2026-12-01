"""Nonzero exit for failed/missed cron jobs; details go to .runtime/monitor.log."""
import sys
import time
from pathlib import Path

JOBS = {"scoring": 30 * 60, "scoring-retry": 90 * 60, "sla": 5 * 60,
        "metrics": 27 * 3600, "maintenance": 27 * 3600, "backup": 27 * 3600,
        "backup-verify": 8 * 86400}


def check_jobs(root, now=None):
    now = time.time() if now is None else now
    errors = []
    for job, max_age in JOBS.items():
        try:
            success = int((root / f"{job}.success").read_text().strip())
            result = int((root / f"{job}.exit").read_text().strip())
        except (OSError, ValueError):
            errors.append(f"{job}: no successful run recorded")
            continue
        if result != 0:
            errors.append(f"{job}: last run failed (exit={result})")
        if now - success > max_age or success > now + 60:
            errors.append(f"{job}: overdue or invalid success timestamp")
    return errors


if __name__ == "__main__":
    errors = check_jobs(Path(__file__).resolve().parents[1] / ".runtime/jobs")
    print("\n".join(errors) if errors else "All scheduled jobs are current.")
    sys.exit(bool(errors))
