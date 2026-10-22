import json
import os
import re
import shutil
import subprocess
from unittest import skipUnless
from uuid import uuid4

from django.conf import settings
from django.contrib.staticfiles import finders
from django.test import Client, LiveServerTestCase, TestCase, skipUnlessDBFeature
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import EmployeeProfile, User
from apps.leads import management_service as operations
from apps.leads.models import Lead, LeadHandlingCycle
from apps.leads.test_management import LeadFixtures
from apps.tracking.models import PageVisit


def node_binary():
    return os.environ.get("CRM_TEST_NODE") or shutil.which("node")


class CRMHTMLTests(LeadFixtures, TestCase):
    def setUp(self):
        self.setup_leads()
        self.client = Client(enforce_csrf_checks=True)

    def test_all_routes_require_login_with_return_path(self):
        for name in ["dashboard", "lead_list", "queue", "team", "notifications", "sla_settings", "lead_detail"]:
            url = reverse(f"crm:{name}", args=[self.lead.pk] if name == "lead_detail" else [])
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("login"), response.url)
            self.assertIn("next=", response.url)

    def test_customer_and_inactive_employee_cannot_open_shell(self):
        customer = User.objects.create_user(username="customer", email="customer@html.test")
        for user in [customer, self.manager]:
            EmployeeProfile.objects.filter(user=self.manager).update(is_active=False)
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("crm:dashboard")).status_code, 403)

    def test_manager_navigation_does_not_expose_privileged_pages_or_foreign_card(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("crm:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'data-nav="team"')
        self.assertNotContains(response, 'data-nav="sla_settings"')
        for name in ["team", "sla_settings"]:
            self.assertEqual(self.client.get(reverse(f"crm:{name}")).status_code, 403)
        self.assertEqual(self.client.get(reverse("crm:lead_detail", args=[self.lead.pk])).status_code, 404)
        self.operate(operations.claim_lead)
        self.assertEqual(self.client.get(reverse("crm:lead_detail", args=[self.lead.pk])).status_code, 200)
        self.operate(operations.assign_lead, actor=self.supervisor, assignee_id=self.other.pk)
        self.assertEqual(self.client.get(reverse("crm:lead_detail", args=[self.lead.pk])).status_code, 404)

    def test_templates_render_named_urls_csrf_and_real_static_assets_without_demo_data(self):
        self.client.force_login(self.supervisor)
        self.supervisor.first_name = '<script>alert("user")</script>'
        self.supervisor.save(update_fields=["first_name"])
        for name in ["dashboard", "lead_list", "queue", "team", "notifications", "sla_settings", "lead_detail"]:
            response = self.client.get(reverse(f"crm:{name}", args=[self.lead.pk] if name == "lead_detail" else []))
            self.assertEqual(response.status_code, 200, name)
            self.assertContains(response, 'name="csrfmiddlewaretoken"')
            self.assertIn("no-store", response["Cache-Control"])
            self.assertNotContains(response, "demo-data.js")
            self.assertNotContains(response, "CRM_DEMO")
            self.assertNotContains(response, '<script>alert("user")</script>')
            config = json.loads(re.search(r'<script id="crm-config" type="application/json">(.*?)</script>', response.content.decode(), re.S).group(1))
            self.assertEqual(config["urls"]["queue"], reverse("crm:queue"))
            self.assertEqual(config["api_base"], "/api/v1/crm/")
            for asset in ["crm/js/api.js", "crm/js/crm.js", "crm/js/theme.js", "crm/css/crm.css"]:
                self.assertIsNotNone(finders.find(asset), asset)
                self.assertContains(response, settings.STATIC_URL + asset)
        self.assertIn("csrftoken", self.client.cookies)
        self.assertFalse(PageVisit.objects.filter(path__startswith="/crm/").exists())

    def test_cookie_from_html_authorizes_real_session_api_and_missing_csrf_is_rejected(self):
        self.client.force_login(self.manager)
        self.client.get(reverse("crm:queue"))
        url = f"/api/v1/crm/leads/{self.lead.pk}/claim/"
        denied = self.client.post(url, "{}", content_type="application/json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        self.assertEqual(denied.status_code, 403)
        accepted = self.client.post(url, "{}", content_type="application/json", HTTP_IDEMPOTENCY_KEY=str(uuid4()), HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value)
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.client.cookies.clear()
        expired = self.client.get("/api/v1/crm/me/")
        self.assertEqual(expired.status_code, 403)
        self.assertTrue(expired.json()["error"]["details"]["authentication_required"])

    def test_new_list_filters_remain_scoped_and_queue_priority_never_fetches_contacts(self):
        api = APIClient()
        api.force_authenticate(self.manager)
        self.operate(operations.claim_lead)
        self.operate(operations.close_lead, status="canceled", result="Отказ")
        self.assertEqual(api.get("/api/v1/crm/leads/", {"closed": "true"}).data["count"], 1)
        self.assertEqual(api.get("/api/v1/crm/leads/", {"closed": "false"}).data["count"], 0)
        self.assertEqual(api.get("/api/v1/crm/leads/", {"search": f"№{self.lead.pk}"}).data["count"], 1)
        fresh = self.make_lead()
        self.assertEqual(api.get("/api/v1/crm/leads/", {"search": f"№{fresh.pk}"}).data["count"], 0)
        queue = api.get("/api/v1/crm/queue/", {"sla_priority": "medium"})
        self.assertEqual(queue.data["count"], 1)
        self.assertNotIn("fullname", queue.data["results"][0])
        self.assertNotIn("phone_number", queue.data["results"][0])
        self.assertEqual(api.get("/api/v1/crm/queue/", {"sla_priority": "high"}).data["count"], 0)

    def test_team_available_filter_excludes_disabled_accounts(self):
        self.other.is_active = False
        self.other.save(update_fields=["is_active"])
        api = APIClient()
        api.force_authenticate(self.supervisor)
        available = api.get("/api/v1/crm/team/", {"assignable": "true"}).data["results"]
        unavailable = api.get("/api/v1/crm/team/", {"assignable": "false"}).data["results"]
        self.assertNotIn(self.other.pk, [item["user_id"] for item in available])
        self.assertIn(self.other.pk, [item["user_id"] for item in unavailable])


@skipUnless(node_binary(), "Node.js is required to execute the actual frontend transport")
@skipUnlessDBFeature("has_select_for_update")
class CRMHTTPWorkflowTests(LeadFixtures, LiveServerTestCase):
    def setUp(self):
        self.setup_leads()

    def test_real_frontend_transport_against_django_http(self):
        env = os.environ.copy()
        env["CRM_TEST_BASE_URL"] = self.live_server_url
        env["CRM_TEST_OTHER_ID"] = str(self.other.pk)
        for role, user in [("MANAGER", self.manager), ("SUPERVISOR", self.supervisor)]:
            client = Client(enforce_csrf_checks=True)
            client.force_login(user)
            client.get(reverse("crm:queue"))
            env[f"CRM_TEST_{role}_SESSION"] = client.cookies[settings.SESSION_COOKIE_NAME].value
            env[f"CRM_TEST_{role}_CSRF"] = client.cookies[settings.CSRF_COOKIE_NAME].value
        result = subprocess.run([node_binary(), str(settings.BASE_DIR / "tests/crm/workflow.cjs")], env=env, capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("CRM workflow OK", result.stdout)
        lead = Lead.objects.get(email="workflow@example.com")
        self.assertEqual(LeadHandlingCycle.objects.filter(lead=lead).count(), 2)
