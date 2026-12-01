from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from apps.catalog.models import Category, Product
from apps.tracking.models import UserEvent
from .models import Lead, LeadSubmission, SLAPolicy


PAYLOAD = {"fullname": "Test Customer", "email": "customer@example.com", "phone_number": "+79991234567",
           "agree_to_policy": True}


class PublicIntakeTests(TestCase):
    def setUp(self):
        category = Category.objects.create(name="Test category")
        self.product = Product.objects.create(category=category, name="Test product", price="99999999.99")

    def test_html_repeated_post_creates_one_lead_and_one_tracking_event(self):
        for _ in range(2):
            self.assertEqual(self.client.post(reverse("leads:create_contact"), PAYLOAD).status_code, 302)
        self.assertEqual(Lead.objects.count(), 1)
        self.assertEqual(UserEvent.objects.filter(event_type="lead_contact_created").count(), 1)

    def test_api_replays_uuid_and_rejects_changed_payload(self):
        token = str(uuid4())
        url = "/api/v1/leads/contact/"
        first = self.client.post(url, PAYLOAD, content_type="application/json", HTTP_IDEMPOTENCY_KEY=token)
        repeated = self.client.post(url, PAYLOAD, content_type="application/json", HTTP_IDEMPOTENCY_KEY=token)
        changed = self.client.post(url, {**PAYLOAD, "comment": "Different"}, content_type="application/json", HTTP_IDEMPOTENCY_KEY=token)
        self.assertEqual((first.status_code, repeated.status_code, changed.status_code), (201, 200, 409))
        self.assertEqual(first.json()["id"], repeated.json()["id"])
        self.assertEqual(Lead.objects.count(), 1)

    def test_cart_retry_after_clear_replays_without_losing_new_items(self):
        session = self.client.session
        session["shop_cart"] = {str(self.product.pk): 2}
        session.save()
        payload = {**PAYLOAD, "submission_id": str(uuid4())}
        self.client.post(reverse("leads:create_cart"), payload)
        self.assertEqual(self.client.session["shop_cart"], {})
        session = self.client.session
        session["shop_cart"] = {str(self.product.pk): 3}
        session.save()
        self.client.post(reverse("leads:create_cart"), payload)
        self.assertEqual(Lead.objects.count(), 1)
        self.assertEqual(self.client.session["shop_cart"], {str(self.product.pk): 3})

    def test_quantity_limits_and_large_valid_line_total(self):
        url = reverse("leads:create_product", args=[self.product.pk])
        for quantity in ("0", "-1", "10001", str(10**30), "bad"):
            self.client.post(url, {**PAYLOAD, "quantity": quantity})
        self.assertEqual(Lead.objects.count(), 0)
        self.client.post(url, {**PAYLOAD, "quantity": "10000"})
        item = Lead.objects.get().items.get()
        self.assertEqual(item.line_total, Decimal("999999999900.00"))

    def test_event_failure_rolls_back_receipt_and_lead(self):
        with patch("apps.leads.submissions.record_event", side_effect=RuntimeError("failed")):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("leads:create_contact"), PAYLOAD)
        self.assertEqual(LeadSubmission.objects.count(), 0)
        self.assertEqual(Lead.objects.count(), 0)

    @override_settings(PUBLIC_REQUEST_LIMITS={"lead": 2, "login": 10, "signup": 5, "password_reset": 5})
    def test_html_api_and_format_suffix_share_rate_limit(self):
        self.assertEqual(self.client.post(reverse("leads:create_contact"), PAYLOAD).status_code, 302)
        self.assertEqual(self.client.post("/api/v1/leads/contact/", PAYLOAD, content_type="application/json").status_code, 200)
        self.assertEqual(self.client.post("/api/v1/leads/contact.json", PAYLOAD, content_type="application/json").status_code, 429)


@skipUnlessDBFeature("has_select_for_update")
class PublicIntakeConcurrencyTests(TransactionTestCase):
    def setUp(self):
        SLAPolicy.objects.get_or_create(version=1)

    def test_two_simultaneous_posts_publish_one_lead(self):
        barrier = Barrier(2)
        token = str(uuid4())

        def submit():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                response = Client().post("/api/v1/leads/contact/", PAYLOAD,
                                         content_type="application/json", HTTP_IDEMPOTENCY_KEY=token)
                return response.status_code, response.json()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(submit) for _ in range(2)]
            results = [future.result(timeout=30) for future in futures]
        self.assertEqual(sorted(status for status, _ in results), [200, 201], results)
        self.assertEqual(len({body["id"] for _, body in results}), 1)
        self.assertEqual(Lead.objects.count(), 1)
