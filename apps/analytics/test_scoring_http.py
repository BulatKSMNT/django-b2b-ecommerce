from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
from threading import Event, Thread
from unittest.mock import patch

from django.core.management import call_command, CommandError
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone

from apps.analytics import services
from apps.analytics.models import LeadScore, LeadScoringState
from apps.analytics.predictors import build_lead_features
from apps.leads import management_service as operations
from apps.leads.test_management import LeadFixtures
from shared.lead_scoring.engine import calculate_score
from shared.lead_scoring.validation import FEATURE_TYPES


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.received.append((self.path, dict(self.headers), body))
        if self.server.pause_next:
            self.server.pause_next = False
            self.server.started.set()
            self.server.release.wait(10)
        status = self.server.status
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        if status == 302:
            self.send_header('Location', self.server.redirect)
        self.end_headers()
        content = self.server.payload
        if content is None:
            content = json.dumps(calculate_score(body)).encode()
        try:
            self.wfile.write(content)
        except BrokenPipeError:
            pass


class HTTPServerMixin:
    def setUp(self):
        super().setUp()
        self.setup_leads()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.status, self.server.payload, self.server.received = 200, None, []
        self.server.pause_next = False
        self.server.started, self.server.release = Event(), Event()
        self.server.redirect = 'http://127.0.0.1:1/leak'
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.settings_override = override_settings(SCORING_BACKEND='http', SCORING_API_TOKEN='test-token',
            SCORING_API_URL=f'http://127.0.0.1:{self.server.server_port}', SCORING_TIMEOUT_SECONDS=1,
            SCORING_MAX_ATTEMPTS=3, SCORING_RETRY_BASE_SECONDS=600)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class ScoringHTTPTests(HTTPServerMixin, LeadFixtures, TestCase):
    def test_legacy_traffic_generator_queues_http_without_network_in_transaction(self):
        call_command('load_catalog', stdout=StringIO())
        before = LeadScoringState.objects.count()
        # Tests run with DEBUG=False; the command refuses to run there without --force.
        with self.assertRaises(CommandError):
            call_command('generate_traffic', stdout=StringIO())
        call_command('generate_traffic', force=True, stdout=StringIO())
        self.assertEqual(LeadScoringState.objects.count(), before + 15)
        self.assertEqual(LeadScoringState.objects.filter(status='pending').count(), before + 15)
        self.assertFalse(self.server.received)
        self.assertFalse(LeadScore.objects.exists())

    def test_real_http_payload_contains_only_scoring_features_and_publishes_metadata(self):
        result = services.process_score_lead(self.lead.pk)
        path, headers, payload = self.server.received[0]
        self.assertEqual(path, '/api/v1/score')
        self.assertEqual(headers['Authorization'], 'Bearer test-token')
        self.assertEqual(set(payload), set(FEATURE_TYPES) | {'features_schema_version'})
        self.assertNotIn('secret@example.com', str(payload))
        self.assertEqual(result.calculation_backend, 'http')
        self.assertEqual(len(result.rules_hash), 64)
        self.assertEqual(result.model_version, '1.0')
        self.assertEqual(LeadScoringState.objects.get(lead=self.lead).attempt_count, 1)

    def test_retry_delays_and_last_result_survive_three_failures(self):
        original = services.process_score_lead(self.lead.pk)
        services.schedule_score_lead(self.lead.pk)
        self.server.status = 503
        clock = timezone.now()
        for attempt, seconds in [(1, 600), (2, 1200), (3, None)]:
            with patch('apps.analytics.services.timezone.now', return_value=clock):
                with self.assertLogs('apps.analytics.services', level='ERROR'):
                    with self.assertRaises(services.ScoringUnavailable): services.process_score_lead(self.lead.pk)
            state = LeadScoringState.objects.get(lead=self.lead)
            self.assertEqual(state.attempt_count, attempt)
            self.assertEqual(state.status, 'pending' if seconds else 'error')
            self.assertEqual(LeadScore.objects.get(lead=self.lead).predicted_at, original.predicted_at)
            if seconds:
                self.assertEqual(state.next_attempt_at, clock + timedelta(seconds=seconds))
                with patch('apps.analytics.services.timezone.now', return_value=clock):
                    with self.assertRaises(services.ScoringBusy): services.process_score_lead(self.lead.pk)
                self.assertFalse(services.pending_scores(clock).filter(lead=self.lead).exists())
                clock = state.next_attempt_at
        self.assertFalse(services.pending_scores(clock).filter(lead=self.lead).exists())
        services.schedule_score_lead(self.lead.pk)
        self.assertEqual(LeadScoringState.objects.get(lead=self.lead).attempt_count, 0)

    def test_service_recovers_on_next_attempt_without_duplicate_score(self):
        self.server.status = 503
        with self.assertLogs('apps.analytics.services', level='ERROR'):
            with self.assertRaises(services.ScoringUnavailable): services.process_score_lead(self.lead.pk)
        state = LeadScoringState.objects.get(lead=self.lead)
        self.server.status = 200
        with patch('apps.analytics.services.timezone.now', return_value=state.next_attempt_at):
            result = services.process_score_lead(self.lead.pk)
        state.refresh_from_db()
        self.assertEqual((state.status, state.attempt_count, state.next_attempt_at, state.error_code), ('ready', 2, None, ''))
        self.assertEqual(LeadScore.objects.filter(lead=self.lead).count(), 1)
        self.assertEqual(result.calculation_backend, 'http')

    def test_new_rules_replace_score_only_after_explicit_calculation_and_preserve_sla(self):
        original = services.process_score_lead(self.lead.pk)
        before = list(self.lead.cycles.values())
        result = calculate_score(build_lead_features(self.lead))
        result['model_version'] = '1.1'
        result['rules_hash'] = 'a' * 64
        self.server.payload = json.dumps(result).encode()
        self.assertEqual(LeadScore.objects.get(lead=self.lead).model_version, original.model_version)
        changed = services.process_score_lead(self.lead.pk, force=True)
        self.assertEqual(changed.model_version, '1.1')
        self.assertEqual(list(self.lead.cycles.values()), before)

    def test_bad_response_and_authentication_failure_are_terminal(self):
        for status, payload, code in [(401,b'{}','authentication_failed'), (422,b'{}','request_rejected'),
            (200,b'not json','invalid_response'), (200,b'{"score": 120}','invalid_response'),
            (200,b'x'*262145,'invalid_response'), (302,b'{}','request_rejected')]:
            with self.subTest(status=status,code=code):
                services.schedule_score_lead(self.lead.pk)
                self.server.status, self.server.payload = status, payload
                with self.assertLogs('apps.analytics.services', level='ERROR') as logs:
                    with self.assertRaises(services.ScoringUnavailable): services.process_score_lead(self.lead.pk)
                state = LeadScoringState.objects.get(lead=self.lead)
                self.assertEqual((state.status,state.error_code),('error',code))
                self.assertNotIn('test-token', str(logs.output))
        self.assertEqual(len(self.server.received), 6)

    def test_timeout_schedules_retry_without_blocking_claim(self):
        self.server.pause_next = True
        with override_settings(SCORING_TIMEOUT_SECONDS=0.02):
            with self.assertLogs('apps.analytics.services', level='ERROR'):
                with self.assertRaises(services.ScoringUnavailable): services.process_score_lead(self.lead.pk)
        self.assertEqual(LeadScoringState.objects.get(lead=self.lead).error_code, 'timeout')
        self.assertEqual(operations.claim_lead(lead_id=self.lead.pk, actor=self.manager, idempotency_key='outage')['status'], 'assigned')

    def test_expired_final_lease_becomes_terminal_and_default_command_honors_delay(self):
        services._begin_calculation(self.lead.pk, False)
        LeadScoringState.objects.filter(lead=self.lead).update(attempt_count=3, lease_expires_at=timezone.now()-timedelta(seconds=1))
        with self.assertLogs('apps.analytics.services', level='ERROR'):
            with self.assertRaises(services.ScoringUnavailable): services.process_score_lead(self.lead.pk)
        self.assertEqual(LeadScoringState.objects.get(lead=self.lead).status, 'error')
        services.schedule_score_lead(self.lead.pk)
        LeadScoringState.objects.filter(lead=self.lead).update(next_attempt_at=timezone.now()+timedelta(hours=1))
        call_command('score_leads', stdout=StringIO())
        self.assertFalse(self.server.received)

    def test_cron_exit_status_reports_failure(self):
        self.server.status = 503
        with self.assertLogs('apps.analytics.services', level='ERROR'):
            with self.assertRaises(CommandError):
                call_command('score_leads', pending=True, fail_on_error=True, stdout=StringIO())


@skipUnlessDBFeature('has_select_for_update')
class ScoringHTTPConcurrencyTests(HTTPServerMixin, LeadFixtures, TransactionTestCase):
    def test_slow_http_does_not_lock_handling_or_publish_stale_response(self):
        self.server.pause_next = True
        def compute():
            close_old_connections()
            try: return services.process_score_lead(self.lead.pk)
            finally: connections.close_all()
        with override_settings(SCORING_TIMEOUT_SECONDS=8):
            with ThreadPoolExecutor(max_workers=1) as pool:
                old = pool.submit(compute)
                try:
                    self.assertTrue(self.server.started.wait(3))
                    operations.claim_lead(lead_id=self.lead.pk, actor=self.manager, idempotency_key='during-http')
                    self.lead.refresh_from_db()
                    self.lead.email = 'new@business.example'
                    self.lead.save(update_fields=['email'])
                    current = services.process_score_lead(self.lead.pk)
                finally:
                    self.server.release.set()
                with self.assertRaises(services.ScoringBusy): old.result(timeout=5)
        self.assertEqual(LeadScore.objects.get(lead=self.lead).predicted_at, current.predicted_at)
        self.assertEqual(LeadScoringState.objects.get(lead=self.lead).attempt_count, 1)
