from datetime import timedelta
from io import StringIO

from django.contrib.auth.tokens import default_token_generator
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.accounts.models import User
from apps.analytics.models import PageDailyMetric
from apps.catalog.models import Category, Product
from apps.leads.models import Lead
from .models import PageVisit, ProductView, UserEvent
from .privacy import sanitize_url


class TrackingPrivacyTests(TestCase):
    def test_live_password_reset_token_never_enters_tracking(self):
        user = User.objects.create_user("alice", "alice@example.com", "Test-password-731")
        token = default_token_generator.make_token(user)
        path = reverse("password_reset_confirm", kwargs={
            "uidb64": urlsafe_base64_encode(force_bytes(user.pk)), "token": token})
        self.assertEqual(self.client.get(path).status_code, 302)
        self.assertFalse(PageVisit.objects.exists())
        self.assertFalse(UserEvent.objects.exists())

    def test_referrer_product_path_and_event_metadata_are_sanitized(self):
        product = Product.objects.create(name="Test", category=Category.objects.create(name="Test"))
        self.client.get(product.get_absolute_url() + "?token=SECRET&utm_source=ads",
                        HTTP_REFERER="http://testserver/accounts/reset/MQ/RESETSECRET/?email=test@example.com")
        page = PageVisit.objects.get()
        view = ProductView.objects.get()
        event = UserEvent.objects.get()
        values = " ".join((page.full_path, page.referer, view.last_path, str(event.metadata)))
        self.assertNotIn("SECRET", values)
        self.assertNotIn("test@example.com", values)
        self.assertIn("utm_source=ads", values)
        self.assertEqual(sanitize_url("https://user:password@example.com/page#secret"), "https://example.com/page")
        self.assertNotIn("SECRET", sanitize_url("/accounts/login/?next=/accounts/reset/MQ/SECRET/"))
        self.assertNotIn("SECRET", sanitize_url("/accounts/login/?next=https%3A%2F%2Fexample.com%2F%3Ftoken%3DSECRET"))

    def test_existing_urls_are_redacted_without_deleting_leads(self):
        lead = Lead.objects.create(fullname="Test", email="test@example.com", phone_number="+79991234567",
                                   referer="https://example.com/?token=SECRET")
        page = PageVisit.objects.create(path="/accounts/reset/MQ/SECRET/", query_string="email=test@example.com")
        for token in ("FIRST", "SECOND"):
            PageDailyMetric.objects.create(date=timezone.localdate(), path=f"/accounts/reset/MQ/{token}/")
        call_command("sanitize_tracking", stdout=StringIO())
        page.refresh_from_db()
        self.assertIn("SECRET", page.path)
        call_command("sanitize_tracking", apply=True, stdout=StringIO())
        page.refresh_from_db()
        lead.refresh_from_db()
        self.assertNotIn("SECRET", page.path + lead.referer)
        self.assertNotIn("test@example.com", page.query_string)
        self.assertEqual(Lead.objects.count(), 1)
        self.assertFalse(PageDailyMetric.objects.exists())

    def test_retention_preserves_recent_events_and_leads(self):
        old = PageVisit.objects.create(path="/old/")
        PageVisit.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=181))
        fresh = PageVisit.objects.create(path="/fresh/")
        lead = Lead.objects.create(fullname="Test", email="test@example.com", phone_number="+79991234567")
        event = UserEvent.objects.create(lead=lead, event_type="lead_contact_created")
        UserEvent.objects.filter(pk=event.pk).update(created_at=timezone.now() - timedelta(days=181))
        call_command("purge_tracking", stdout=StringIO())
        self.assertTrue(PageVisit.objects.filter(pk=old.pk).exists())
        call_command("purge_tracking", apply=True, stdout=StringIO())
        self.assertFalse(PageVisit.objects.filter(pk=old.pk).exists())
        self.assertTrue(PageVisit.objects.filter(pk=fresh.pk).exists())
        self.assertTrue(Lead.objects.filter(pk=lead.pk).exists())
