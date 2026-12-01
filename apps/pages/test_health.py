from unittest.mock import patch
from django.db import OperationalError
from django.test import TestCase
from apps.tracking.models import PageVisit, Visitor


class HealthTests(TestCase):
    def test_health_checks_database_without_creating_tracking(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertFalse(PageVisit.objects.exists())
        self.assertFalse(Visitor.objects.exists())

    def test_unavailable_database_returns_503_without_internal_details(self):
        with patch("config.health.connection.cursor", side_effect=OperationalError("private connection details")):
            response = self.client.get("/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "unavailable"})
