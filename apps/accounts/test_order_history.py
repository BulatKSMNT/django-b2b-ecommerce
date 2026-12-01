from decimal import Decimal

from django.test import RequestFactory, TestCase
from django.urls import reverse

from apps.catalog.models import Category, Product
from apps.leads.models import Lead, LeadItem
from .models import Profile, User
from .order_history import present_order, profile_leads
from .services import ACTIVE_PROFILE_SESSION_KEY


class OrderHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("customer", "customer@example.com")
        cls.profile = cls.user.profiles.get(is_default=True)
        cls.company = Profile.objects.create(user=cls.user, name="Компания клиента", profile_type="company")
        cls.other_user = User.objects.create_user("another", "another@example.com")
        cls.foreign_profile = cls.other_user.profiles.get(is_default=True)
        cls.category = Category.objects.create(name="Панели")
        cls.product = Product.objects.create(category=cls.category, name="Текущее название", price="900.00")
        cls.leads = {}
        for status in Lead.Status.values:
            lead = cls.make_lead(cls.profile, status=status)
            cls.leads[status] = lead
        cls.company_lead = cls.make_lead(cls.company)
        cls.foreign_lead = cls.make_lead(cls.foreign_profile)
        cls.guest_lead = cls.make_lead(None)

    @classmethod
    def make_lead(cls, profile, *, status=Lead.Status.NEW):
        return Lead.objects.create(profile=profile, status=status, source=Lead.Source.CART,
            fullname="Заказчик", email="customer@example.com", phone_number="+79991234567",
            manager_comment="INTERNAL_ONLY_MANAGER_NOTE", next_action="INTERNAL_ONLY_NEXT_ACTION")

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("accounts:order_list")

    def detail_url(self, lead):
        return reverse("accounts:order_detail", args=[lead.pk])

    def add_item(self, lead, **kwargs):
        values = dict(product=self.product, product_name="Панель на момент заявки", category_name="Панели",
                      quantity=3, product_price=Decimal("25.00"), line_total=Decimal("75.00"),
                      snapshot={"attributes": {"Толщина": "100 мм", "items": "Дополнительное свойство"}})
        values.update(kwargs)
        return LeadItem.objects.create(lead=lead, **values)

    def test_authentication_is_required(self):
        self.client.logout()
        for url in (self.url, self.detail_url(self.leads[Lead.Status.NEW])):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("login"), response.url)
            self.assertIn("next=", response.url)

    def test_list_and_counts_are_scoped_to_active_profile(self):
        response = self.client.get(self.url, {"profile_id": self.foreign_profile.pk})
        self.assertEqual({order["id"] for order in response.context["orders"]}, {lead.pk for lead in self.leads.values()})
        self.assertEqual(response.context["order_counts"], {"all": 7, "open": 5, "completed": 1, "canceled": 1})
        self.assertIn("no-store", response["Cache-Control"])

    def test_other_profile_detail_is_hidden_until_explicit_switch(self):
        self.assertEqual(self.client.get(self.detail_url(self.company_lead)).status_code, 404)
        self.assertEqual(self.client.get(self.detail_url(self.foreign_lead)).status_code, 404)
        self.assertEqual(self.client.get(self.detail_url(self.guest_lead)).status_code, 404)
        response = self.client.post(reverse("accounts:profile_switch", args=[self.company.pk]), {"next": self.url}, follow=True)
        self.assertEqual([order["id"] for order in response.context["orders"]], [self.company_lead.pk])
        self.assertEqual(self.client.get(self.detail_url(self.company_lead)).status_code, 200)
        self.assertEqual(self.client.get(self.detail_url(self.leads[Lead.Status.NEW])).status_code, 404)

    def test_forged_profile_and_staff_flags_do_not_bypass_ownership(self):
        self.user.is_staff = self.user.is_superuser = True
        self.user.save(update_fields=["is_staff", "is_superuser"])
        session = self.client.session
        session[ACTIVE_PROFILE_SESSION_KEY] = self.foreign_profile.pk
        session.save()
        self.assertEqual(self.client.get(self.detail_url(self.foreign_lead)).status_code, 404)
        self.assertEqual(self.client.post(reverse("accounts:profile_switch", args=[self.foreign_profile.pk])).status_code, 404)
        self.assertEqual(self.client.get(self.url).context["order_counts"]["all"], 7)

    def test_status_groups_include_open_successful_and_unsuccessful_leads(self):
        for status, expected in (("open", 5), ("completed", 1), ("canceled", 1), ("all", 7), ("invalid", 7)):
            with self.subTest(status=status):
                response = self.client.get(self.url, {"status": status})
                self.assertEqual(response.context["page_obj"].paginator.count, expected)

    def test_search_uses_historical_names_without_duplicate_rows(self):
        lead = self.leads[Lead.Status.COMPLETED]
        self.add_item(lead)
        self.add_item(lead)
        self.add_item(self.foreign_lead)
        response = self.client.get(self.url, {"q": "Панель"})
        self.assertEqual([order["id"] for order in response.context["orders"]], [lead.pk])
        self.assertEqual(response.context["orders"][0]["known_amount"], Decimal("150.00"))
        self.assertEqual(self.client.get(self.url, {"q": f"#{lead.pk}"}).context["orders"][0]["id"], lead.pk)

    def test_pagination_preserves_filters_and_handles_invalid_parameters(self):
        for _ in range(13):
            self.add_item(self.make_lead(self.profile, status=Lead.Status.COMPLETED))
        response = self.client.get(self.url, {"status": "completed", "q": "Панель"})
        self.assertEqual(len(response.context["orders"]), 12)
        self.assertContains(response, "status=completed&amp;q=")
        second = self.client.get(self.url, {"status": "completed", "q": "Панель", "page": 2})
        self.assertEqual(len(second.context["orders"]), 1)
        first_ids = {order["id"] for order in response.context["orders"]}
        self.assertNotIn(second.context["orders"][0]["id"], first_ids)
        self.assertEqual(self.client.get(self.url, {"page": "bad", "q": "9" * 300}).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:order_detail", args=[10**50])).status_code, 404)

    def test_detail_preserves_snapshots_after_product_changes_and_deletion(self):
        lead = self.leads[Lead.Status.COMPLETED]
        self.add_item(lead)
        self.product.name = "Другое текущее название"
        self.product.price = Decimal("1500.00")
        self.product.save()
        response = self.client.get(self.detail_url(lead))
        self.assertContains(response, "Панель на момент заявки")
        self.assertContains(response, "100 мм")
        self.assertContains(response, "Дополнительное свойство")
        self.assertNotContains(response, "Другое текущее название")
        self.assertEqual(response.context["order"]["known_amount"], Decimal("75.00"))
        self.product.delete()
        response = self.client.get(self.detail_url(lead))
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["order"]["items"][0]["url"])
        self.assertContains(response, "Панель на момент заявки")

    def test_customer_projection_hides_crm_details_and_escapes_customer_input(self):
        lead = self.leads[Lead.Status.NEW]
        lead.comment = '<script>alert("xss")</script>'
        lead.save(update_fields=["comment"])
        response = self.client.get(self.detail_url(lead))
        self.assertNotContains(response, "INTERNAL_ONLY")
        self.assertNotIn("manager_comment", response.context["order"])
        self.assertNotContains(response, '<script>alert("xss")</script>')
        self.assertContains(response, "&lt;script&gt;")
        self.assertIn("private", response["Cache-Control"])

    def test_unknown_prices_are_not_presented_as_zero_or_complete_total(self):
        lead = self.leads[Lead.Status.NEW]
        self.add_item(lead, product_price=None, line_total=None)
        response = self.client.get(self.detail_url(lead))
        self.assertContains(response, "По запросу")
        self.assertFalse(response.context["order"]["has_priced_items"])
        self.add_item(lead, product_price=Decimal("0.00"), line_total=Decimal("0.00"))
        response = self.client.get(self.detail_url(lead))
        self.assertTrue(response.context["order"]["has_priced_items"])
        self.assertTrue(response.context["order"]["has_unpriced_items"])
        self.assertContains(response, "Указана сумма позиций с известной ценой.")

    def test_empty_profile_contact_lead_and_navigation(self):
        empty = Profile.objects.create(user=self.user, name="Новый профиль")
        response = self.client.post(reverse("accounts:profile_switch", args=[empty.pk]), {"next": self.url}, follow=True)
        self.assertContains(response, "Здесь появятся ваши заявки")
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, self.url)
        self.assertEqual(response.context["order_counts"]["all"], 0)
        self.assertNotContains(response, "История заказов будет доступна позже")
        self.make_lead(empty)
        response = self.client.get(self.url)
        self.assertContains(response, "Обращение без товарных позиций")
        self.assertContains(self.client.get(reverse("accounts:profile_list")), "Открыть заявки")

    def test_history_reads_do_not_allow_status_changes(self):
        lead = self.leads[Lead.Status.NEW]
        for url in (self.url, self.detail_url(lead)):
            self.assertEqual(self.client.post(url, {"status": "completed"}).status_code, 405)
        lead.refresh_from_db()
        self.assertEqual(lead.status, Lead.Status.NEW)

    def test_public_submission_appears_in_its_profile_history(self):
        self.client.post(reverse("accounts:profile_switch", args=[self.company.pk]), {})
        response = self.client.post(reverse("leads:create_contact"), {
            "fullname": "Новый заказчик", "email": "new@example.com",
            "phone_number": "+79991234567", "agree_to_policy": True,
        })
        self.assertEqual(response.status_code, 302)
        created = Lead.objects.get(fullname="Новый заказчик")
        self.assertEqual(created.profile, self.company)
        self.assertContains(self.client.get(self.detail_url(created)), "Новый заказчик")

    def test_list_projection_does_not_query_once_per_order(self):
        for lead in self.leads.values():
            self.add_item(lead)
        request = RequestFactory().get(self.url)
        request.user, request.profile = self.user, self.profile
        with self.assertNumQueries(2):
            rows = [present_order(lead) for lead in profile_leads(request).prefetch_related("items")]
        self.assertEqual(len(rows), 7)
