"""Opt-in smoke test: briefly stops scoring-api, uses an isolated PostgreSQL DB.

Run from the host with the same PostgreSQL environment as manage.py test.
Never invoke this against a production service: scoring-api is restarted.
"""
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.test_postgres')

import django
django.setup()

from django.conf import settings
from django.test import TransactionTestCase, override_settings
from django.test.runner import DiscoverRunner
from rest_framework.test import APIClient

from apps.accounts.models import EmployeeProfile, User
from apps.analytics.models import LeadScore, LeadScoringState
from apps.analytics.services import process_score_lead, schedule_score_lead, ScoringUnavailable
from apps.leads.models import Lead


def compose(*args):
    subprocess.run(['docker', 'compose', *args], cwd=ROOT, check=True, timeout=45)


def wait_healthy():
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            with urlopen('http://127.0.0.1:8001/health', timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError('FastAPI did not become healthy')


@override_settings(SCORING_BACKEND='http', SCORING_API_URL='http://127.0.0.1:8001')
class DockerScoringSmoke(TransactionTestCase):
    def test_outage_recovery_and_full_crm_lifecycle(self):
        wait_healthy()
        api = APIClient()
        created = api.post('/api/v1/leads/contact/', {
            'fullname': 'Проверка интеграции', 'email': 'scoring-smoke@example.com',
            'phone_number': '+79990000000', 'comment': 'Изолированная тестовая база',
            'agree_to_policy': True,
        }, format='json')
        self.assertEqual(created.status_code, 201, created.data)
        lead = Lead.objects.get(email='scoring-smoke@example.com')
        original = process_score_lead(lead.pk)
        self.assertEqual(original.calculation_backend, 'http')
        cycle = lead.cycles.get()
        deadlines = (cycle.response_due_at, cycle.resolution_due_at, cycle.policy_snapshot)
        schedule_score_lead(lead.pk)
        manager = User.objects.create_user(username='scoring-smoke', email='manager@example.com')
        EmployeeProfile.objects.create(user=manager)
        api.force_authenticate(manager)

        def action(name, **data):
            lead.refresh_from_db()
            response = api.post(f'/api/v1/crm/leads/{lead.pk}/{name}/',
                {'expected_version': lead.version, **data}, format='json',
                HTTP_IDEMPOTENCY_KEY=str(uuid4()))
            self.assertEqual(response.status_code, 200, response.data)

        try:
            compose('stop', 'scoring-api')
            with self.assertRaises(ScoringUnavailable):
                process_score_lead(lead.pk)
            state = LeadScoringState.objects.get(lead=lead)
            self.assertEqual(state.status, 'pending')
            self.assertIsNotNone(state.next_attempt_at)
            self.assertEqual(LeadScore.objects.get(lead=lead).predicted_at, original.predicted_at)
            queue = api.get('/api/v1/crm/queue/')
            self.assertEqual(queue.status_code, 200)
            self.assertEqual(queue.data['count'], 1)
            self.assertNotIn('email', queue.data['results'][0])
            action('claim')
            self.assertEqual(api.get(f'/api/v1/crm/leads/{lead.pk}/').status_code, 200)
            action('transition', status='in_progress')
            action('interactions', channel='phone', direction='outbound', result='success', description='Контакт состоялся')
            action('transition', status='contacted')
            action('transition', status='qualified')
        finally:
            compose('start', 'scoring-api')
            wait_healthy()
        with patch('apps.analytics.services.timezone.now', return_value=state.next_attempt_at):
            restored = process_score_lead(lead.pk)
        state.refresh_from_db()
        self.assertEqual((state.status, state.attempt_count), ('ready', 2))
        self.assertEqual(restored.calculation_backend, 'http')
        self.assertEqual(LeadScore.objects.filter(lead=lead).count(), 1)
        cycle.refresh_from_db()
        self.assertEqual((cycle.response_due_at, cycle.resolution_due_at, cycle.policy_snapshot), deadlines)
        action('transition', status='completed', result='Проверочный заказ')
        action('reopen', reason='Повторное обращение')
        self.assertEqual(lead.cycles.count(), 2)


if __name__ == '__main__':
    if not settings.SCORING_API_TOKEN:
        sys.exit('Configure .env.scoring before running the smoke test.')
    # Separate name avoids colliding with the normal test suite.
    settings.DATABASES['default']['TEST']['NAME'] = 'test_lider_scoring_docker'
    sys.exit(bool(DiscoverRunner(verbosity=2, interactive=False).run_tests(['__main__.DockerScoringSmoke'])))
