"""Check crontab replacement without touching the host scheduler."""
from pathlib import Path
import runpy
import subprocess
from unittest.mock import patch

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/install_cron.py'


def invoke(existing, args=()):
    writes = []

    def run(command, **kwargs):
        if command[-1] == '-':
            writes.append(kwargs['input'])
            return subprocess.CompletedProcess(command, 0)
        return subprocess.CompletedProcess(command, 0, writes[-1] if writes else existing, '')

    with patch('sys.argv', [str(SCRIPT), *args]), patch('subprocess.run', side_effect=run):
        runpy.run_path(str(SCRIPT), run_name='__main__')
    return writes


def test_install_preserves_other_jobs_and_reinstallation_is_idempotent():
    original = 'MAILTO=""\n17 3 * * * /usr/bin/true\n'
    updated, = invoke(original)
    assert updated.startswith(original)
    assert '*/10 * * * * ' in updated
    assert updated.count(' scoring\n') == 1
    assert updated.count(' scoring-retry\n') == 1
    assert updated.count(' sla\n') == 1
    for job in ('metrics', 'maintenance', 'backup', 'backup-verify', 'monitor'):
        assert updated.count(f' {job}\n') == 1
    assert invoke(updated) == [updated]


def test_dry_run_does_not_write():
    assert invoke('', ['--dry-run']) == []


@pytest.mark.parametrize('existing', [
    f'# BEGIN LIDER SCORING {SCRIPT.parents[1]}\n',
    '* * * * * docker compose exec -T web python manage.py score_leads --pending\n',
])
def test_ambiguous_schedules_are_left_untouched(existing):
    with pytest.raises(SystemExit):
        invoke(existing)


def test_monitor_reports_failure_and_stale_success(tmp_path):
    module = runpy.run_path(str(SCRIPT.parent / 'monitor_jobs.py'))
    for job in module['JOBS']:
        (tmp_path / f'{job}.success').write_text('1000000')
        (tmp_path / f'{job}.exit').write_text('0')
    assert module['check_jobs'](tmp_path, now=1000000) == []
    (tmp_path / 'scoring.exit').write_text('1')
    assert any('scoring: last run failed' in error for error in module['check_jobs'](tmp_path, now=1000000))
    assert any('sla: overdue' in error for error in module['check_jobs'](tmp_path, now=1000400))
