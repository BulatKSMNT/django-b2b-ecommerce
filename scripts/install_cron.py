"""Install only this project's managed block, preserving other user cron jobs."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys

parser = argparse.ArgumentParser()
parser.add_argument('--dry-run', action='store_true')
args = parser.parse_args()
project = Path(__file__).resolve().parents[1]
runner = project / 'scripts/run_scheduled_job.sh'
start = f'# BEGIN LIDER SCORING {project}'
end = f'# END LIDER SCORING {project}'
command = '/bin/bash ' + shlex.quote(str(runner))
if any(c in str(project) for c in ('\n', '\r', '%')):
    sys.exit('Project path cannot contain newlines or cron percent escapes.')
block = (f'{start}\n*/10 * * * * {command} scoring\n15 * * * * {command} scoring-retry\n'
         f'* * * * * {command} sla\n10 1 * * * {command} metrics\n'
         f'30 1 * * * {command} maintenance\n0 2 * * * {command} backup\n'
         f'0 3 * * 0 {command} backup-verify\n*/5 * * * * {command} monitor\n{end}\n')
env = {**os.environ, 'LC_ALL': 'C'}
current = subprocess.run(['/usr/bin/crontab', '-l'], capture_output=True, text=True, env=env)
if current.returncode and 'no crontab for' not in current.stderr.lower():
    sys.exit('Cannot read current crontab: ' + current.stderr.strip())
existing = current.stdout
if start in existing or end in existing:
    if existing.count(start) != 1 or existing.count(end) != 1 or existing.index(end) < existing.index(start):
        sys.exit('Malformed managed block; current crontab was not changed.')
    before, rest = existing.split(start, 1)
    _, after = rest.split(end, 1)
    existing = before + after.lstrip('\n')
# Do not silently introduce a second schedule for legacy LIDER jobs.
if any(not line.lstrip().startswith('#') and ('score_leads' in line or 'check_lead_sla' in line) for line in existing.splitlines()):
    sys.exit('Existing scoring/SLA schedule requires review before installing the managed block.')
if args.dry_run:
    print(block, end='')
    print('Existing cron entries will be preserved.')
else:
    updated = existing.rstrip('\n') + ('\n\n' if existing.strip() else '') + block
    subprocess.run(['/usr/bin/crontab', '-'], input=updated, text=True, check=True, env=env)
    verified = subprocess.run(['/usr/bin/crontab', '-l'], capture_output=True, text=True, check=True, env=env)
    if block not in verified.stdout:
        sys.exit('Managed block was not found after installation.')
    print('Installed scoring, SLA, daily metrics/maintenance/backup, weekly restore verification and monitoring. Other jobs preserved.')
