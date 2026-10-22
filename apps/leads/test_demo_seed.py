from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.db.models import F
from django.test import TestCase, override_settings

from apps.accounts.models import User
from apps.analytics.models import LeadScore, LeadScoringState
from apps.catalog.models import Product
from apps.leads.demo_data import CAMPAIGN, EMPLOYEES, SCENARIOS
from apps.leads.models import Lead, LeadEvent, LeadHandlingCycle, LeadInteraction, Notification
from apps.leads.test_management import LeadFixtures
from apps.tracking.models import PageVisit, UserEvent


class CRMSeedTests(LeadFixtures, TestCase):
    def setUp(self):
        self.setup_leads()

    def seed(self, **options):
        output = StringIO()
        call_command("seed_crm_demo", actor=self.administrator.username, stdout=output, **options)
        return output.getvalue()

    def test_real_scenarios_snapshots_and_repeat_preserve_existing_data(self):
        call_command("load_catalog", stdout=StringIO())
        product = Product.objects.first()
        Product.objects.filter(pk=product.pk).update(price="123.45", description="Описание пользователя")
        visit = PageVisit.objects.create(path="/existing/")
        event = UserEvent.objects.create(event_type="product_view", product=product)
        old_lead = Lead.objects.values().get(pk=self.lead.pk)
        old_product = Product.objects.values().get(pk=product.pk)
        self.seed()
        leads = Lead.objects.filter(utm_campaign=CAMPAIGN)
        self.assertEqual(leads.count(), len(SCENARIOS))
        self.assertEqual(Product.objects.count(), 90)
        self.assertEqual(set(leads.values_list("status", flat=True)), set(Lead.Status.values))
        self.assertEqual(leads.filter(status="new", assignee__isnull=True).count(), 8)
        self.assertEqual(LeadHandlingCycle.objects.filter(lead__in=leads, number=2).count(), 1)
        self.assertEqual(LeadScore.objects.filter(lead__in=leads).count(), 34)
        self.assertEqual(LeadScoringState.objects.filter(lead__in=leads, status="pending").count(), 2)
        self.assertTrue(LeadEvent.objects.filter(lead__in=leads, kind="sla_response_overdue").exists())
        self.assertTrue(LeadEvent.objects.filter(lead__in=leads, kind="sla_response_warning").exists())
        self.assertTrue(Notification.objects.filter(event__lead__in=leads).exists())
        self.assertFalse(LeadInteraction.objects.filter(lead__in=leads, occurred_at__lt=F("cycle__started_at")).exists())
        for lead in leads.prefetch_related("items"):
            for item in lead.items.all():
                self.assertTrue(item.snapshot["attributes"])
                self.assertEqual(item.line_total, item.product_price * item.quantity if item.product_price else None)
        for username, _, _ in EMPLOYEES:
            user = User.objects.get(username=username)
            self.assertFalse(user.has_usable_password())
            self.assertFalse(user.is_staff)
            self.assertFalse(user.is_superuser)
        models = [Product, Lead, LeadEvent, LeadInteraction, Notification, PageVisit, UserEvent]
        before_repeat = [model.objects.count() for model in models]
        self.assertIn("Заявки: добавлено 0", self.seed())
        self.assertEqual(before_repeat, [model.objects.count() for model in models])
        self.assertEqual(old_lead, Lead.objects.values().get(pk=self.lead.pk))
        self.assertEqual(old_product, Product.objects.values().get(pk=product.pk))
        self.assertEqual(visit.created_at, PageVisit.objects.get(pk=visit.pk).created_at)
        self.assertEqual(event.created_at, UserEvent.objects.get(pk=event.pk).created_at)

    def test_dry_run_rolls_back_catalog_leads_employees_and_events(self):
        models = [Product, Lead, User, LeadEvent, Notification, PageVisit, UserEvent]
        before = [model.objects.count() for model in models]
        self.assertIn("DRY RUN", self.seed(dry_run=True))
        self.assertEqual(before, [model.objects.count() for model in models])

    @override_settings(SCORING_BACKEND='http')
    def test_http_seed_queues_without_network_inside_its_transaction(self):
        with patch('apps.analytics.services.calculate_remote') as remote:
            self.seed()
        remote.assert_not_called()
        leads = Lead.objects.filter(utm_campaign=CAMPAIGN)
        self.assertEqual(leads.count(), len(SCENARIOS))
        self.assertEqual(LeadScoringState.objects.filter(lead__in=leads, status='pending').count(), len(SCENARIOS))
        self.assertFalse(LeadScore.objects.filter(lead__in=leads).exists())

    def test_username_collision_does_not_adopt_user_or_leave_partial_catalog(self):
        user = User.objects.create_user(username=EMPLOYEES[0][0], email="real@example.com", password=None)
        before = Product.objects.count()
        with self.assertRaises(CommandError):
            self.seed()
        self.assertEqual(Product.objects.count(), before)
        self.assertFalse(Lead.objects.filter(utm_campaign=CAMPAIGN).exists())
        self.assertFalse(hasattr(User.objects.get(pk=user.pk), "employee_profile"))
