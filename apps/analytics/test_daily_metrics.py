from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.catalog.models import Category, Product
from apps.leads.models import Lead, LeadItem
from apps.tracking.models import UserEvent
from .models import ProductDailyMetric


class DailyMetricsTests(TestCase):
    def test_yesterdays_cart_product_is_counted_in_todays_lead(self):
        product = Product.objects.create(name="Test", category=Category.objects.create(name="Test"))
        lead = Lead.objects.create(source="cart", fullname="Test", email="test@example.com", phone_number="+79991234567")
        LeadItem.objects.create(lead=lead, product=product, product_name=product.name, quantity=3)
        event = UserEvent.objects.create(event_type="cart_add", product=product)
        UserEvent.objects.filter(pk=event.pk).update(created_at=timezone.now() - timedelta(days=1))
        today = timezone.localdate().isoformat()
        for _ in range(2):
            call_command("build_daily_metrics", date=today, stdout=StringIO())
        metric = ProductDailyMetric.objects.get()
        self.assertEqual((metric.product_views, metric.cart_adds, metric.lead_count, metric.lead_quantity), (0, 0, 1, 3))
        with patch("apps.analytics.management.commands.build_daily_metrics.Command.build_product_metrics", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                call_command("build_daily_metrics", date=today, stdout=StringIO())
        self.assertEqual(ProductDailyMetric.objects.get().lead_count, 1)
