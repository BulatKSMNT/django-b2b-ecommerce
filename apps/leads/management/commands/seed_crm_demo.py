"""Add a bounded, repeatable dataset without touching existing leads or traffic."""
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.core.management import BaseCommand, CommandError, call_command
from django.db import transaction
from django.db.models import Count, F
from django.http import HttpRequest
from django.utils import timezone

from apps.accounts.access import require_administrator
from apps.accounts.employee_services import create_employee
from apps.accounts.models import EmployeeProfile, User
from apps.analytics.models import LeadScoringState
from apps.analytics.services import process_score_lead
from apps.catalog.models import Attribute, Category, Product, ProductAttributeValue
from apps.leads import management_service as operations
from apps.leads.demo_data import CAMPAIGN, EMPLOYEES, PRODUCTS, PROJECTS, SCENARIOS
from apps.leads.forms import LeadForm
from apps.leads.models import Lead, SLAPolicy
from apps.leads.services import create_contact_lead, create_product_lead, create_cart_lead_from_cart_data
from apps.tracking.models import PageVisit, UserEvent, Visitor
from apps.tracking.services import record_event


class Command(BaseCommand):
    help = "Добавить учебный каталог и 36 заявок CRM; повторный запуск не дублирует записи."

    def add_arguments(self, parser):
        parser.add_argument("--actor", help="Username существующего администратора; по умолчанию первый активный superuser.")
        parser.add_argument("--dry-run", action="store_true", help="Проверить сценарий и откатить добавленные данные.")

    @transaction.atomic
    def handle(self, *args, **options):
        # One permanent row serializes repeat invocations, including with different actors.
        if not SLAPolicy.objects.select_for_update().filter(version=1).first():
            raise CommandError("Сначала примените существующие миграции SLA.")
        actor = (User.objects.filter(username=options["actor"], is_active=True).first() if options["actor"]
                 else User.objects.filter(is_superuser=True, is_active=True).order_by("pk").first())
        if actor is None:
            raise CommandError("Нужен существующий активный администратор (--actor username).")
        require_administrator(actor)
        before_products = Product.objects.count()
        call_command("load_catalog", stdout=StringIO())
        products = self.catalog()
        existing = set(Lead.objects.filter(utm_campaign=CAMPAIGN).values_list("email", flat=True))
        expected = {self.email(index) for index in range(len(SCENARIOS))}
        if existing - expected:
            raise CommandError("Метка набора занята другими заявками; изменения отменены.")
        created_ids = []
        if existing != expected:
            employees = self.employees(actor)
            # Include an already assignable administrator so the current user's My tab has examples.
            if EmployeeProfile.objects.filter(user=actor, is_active=True, is_available=True).exists():
                employees.append(actor)
            for index, scenario in enumerate(SCENARIOS):
                if self.email(index) in existing:
                    continue
                lead = self.make_lead(index, scenario, products)
                self.handle_lead(lead, index, scenario, actor, employees[index % len(employees)])
                # Keep two new requests pending for the existing background scoring command.
                # This seed is atomic. HTTP must run later, after its transaction commits.
                if index not in {0, 1} and settings.SCORING_BACKEND == 'local':
                    process_score_lead(lead.pk)
                operations.check_lead_sla(lead.pk)
                created_ids.append(lead.pk)
        counts = list(Lead.objects.filter(utm_campaign=CAMPAIGN).order_by("status").values("status").annotate(count=Count("id")))
        self.stdout.write(f"Товары: добавлено {Product.objects.count() - before_products}, всего {Product.objects.count()}.")
        self.stdout.write(f"Заявки: добавлено {len(created_ids)}, учебных всего {len(existing) + len(created_ids)}.")
        self.stdout.write(f"Статусы учебных заявок: {counts}")
        if created_ids:
            self.stdout.write(f"ID новых заявок: {created_ids}")
        if options["dry_run"]:
            transaction.set_rollback(True)
            self.stdout.write("DRY RUN: все изменения отменены.")
        else:
            self.stdout.write(self.style.SUCCESS("Готово. /crm/ — кабинет; /catalog/ — каталог."))
            if created_ids and settings.SCORING_BACKEND == 'http':
                self.stdout.write("Скоринг новых заявок ожидает score_leads --pending или cron.")

    @staticmethod
    def email(index):
        return f"request-{index + 1:03d}@lider-demo.example"

    def catalog(self):
        products = []
        for category_name, name, price, unit, specification in PRODUCTS:
            category = Category.objects.get(name=category_name)
            product, created = Product.objects.get_or_create(category=category, name=name, defaults={
                "price": Decimal(price) if price else None,
                "description": f"{specification}. Единица продажи: {unit}. Учебная позиция LIDER; цена иллюстративная.",
                "sort_order": 100,
            })
            if created:
                for label, value in [("Единица продажи", unit), ("Спецификация", specification)]:
                    attribute, _ = Attribute.objects.get_or_create(category=category, name=label)
                    ProductAttributeValue.objects.create(product=product, attribute=attribute, value=value)
            if not product.is_active or not category.is_active:
                raise CommandError(f"Позиция отключена: {name}. Существующие настройки не менялись.")
            products.append(product)
        return products

    def employees(self, actor):
        employees = []
        for username, first_name, last_name in EMPLOYEES:
            email = f"{username}@staff.lider-demo.example"
            user = User.objects.filter(username=username).first()
            if user is None:
                user = User.objects.create_user(username=username, email=email, password=None,
                                                first_name=first_name, last_name=last_name)
                create_employee(actor=actor, user_id=user.pk, role="manager")
            elif user.email != email:
                raise CommandError(f"Username {username} уже занят: набор полностью отменён.")
            if not user.is_active or not EmployeeProfile.objects.filter(user=user, role="manager", is_active=True, is_available=True).exists():
                raise CommandError(f"Учебный сотрудник {username} недоступен. Его настройки не изменялись.")
            employees.append(user)
        return employees

    def make_lead(self, index, scenario, products):
        company, contact, description, bundle = PROJECTS[index % len(PROJECTS)]
        source = "contact" if index % 6 == 0 else "product" if index % 3 == 1 else "cart"
        visitor = Visitor.objects.create(first_user_agent=CAMPAIGN, last_user_agent=CAMPAIGN)
        request = HttpRequest()
        request.user = AnonymousUser()
        request.visitor = visitor
        request.session = SessionStore()
        request.path = f"/leads/{source}/"
        request.GET = {"utm_source": "demo", "utm_medium": "seed", "utm_campaign": CAMPAIGN}
        form = LeadForm(data={
            "fullname": f"[Демо] {company} — {contact}", "email": self.email(index),
            "phone_number": f"+7999000{index + 1:04d}", "agree_to_policy": True,
            "comment": f"{description}\nУчебная заявка {index + 1:02d}. Контакты вымышлены; связь не требуется.",
        })
        if not form.is_valid():
            raise CommandError(f"Ошибка учебной формы: {form.errors.as_json()}")
        items = [{"product": products[item], "quantity": quantity} for item, quantity in bundle]
        if source == "contact":
            lead = create_contact_lead(request, form)
        elif source == "product":
            lead = create_product_lead(request, form, items[0]["product"], items[0]["quantity"])
        else:
            lead = create_cart_lead_from_cart_data(request, form, {"items": items})

        # Only this freshly created lead is dated into the past. Preserve the service's SLA intervals.
        cycle = lead.cycles.get()
        if scenario in {"completed", "canceled", "reopened"}:
            age = timedelta(days=2 + index % 5)
        else:
            response = cycle.response_due_at - cycle.started_at
            resolution = cycle.resolution_due_at - cycle.started_at
            warning = cycle.response_warning_at - cycle.started_at
            age = [timedelta(minutes=10), (warning + response) / 2, response + timedelta(minutes=30), resolution + timedelta(hours=2)][index % 4]
        Lead.objects.filter(pk=lead.pk).update(created_at=F("created_at") - age)
        lead.cycles.filter(pk=cycle.pk).update(**{field: F(field) - age for field in (
            "started_at", "response_due_at", "resolution_due_at", "response_warning_at", "resolution_warning_at",
        )})
        lead.history_events.filter(kind="created").update(created_at=F("created_at") - age, data={"source": source, "demo_dataset": CAMPAIGN})
        lead.refresh_from_db()
        LeadScoringState.objects.filter(lead=lead).update(requested_at=lead.created_at)
        self.behavior(request, lead, items)
        return lead

    def behavior(self, request, lead, items):
        started = lead.created_at - timedelta(hours=2)
        Visitor.objects.filter(pk=request.visitor.pk).update(first_seen_at=started, last_seen_at=lead.created_at)
        for index, item in enumerate(items):
            product = item["product"]
            request.path = product.get_absolute_url()
            occurred = started + timedelta(minutes=10 * index)
            visit = PageVisit.objects.create(visitor=request.visitor, path=request.path, route_name="catalog:product_detail", duration_ms=45000 + index * 10000, utm_campaign=CAMPAIGN)
            PageVisit.objects.filter(pk=visit.pk).update(created_at=occurred)
            event = record_event(request, "product_view", product=product, metadata={"demo_dataset": CAMPAIGN})
            UserEvent.objects.filter(pk=event.pk).update(created_at=occurred)
            if lead.source == "cart":
                event = record_event(request, "cart_add", product=product, metadata={"demo_dataset": CAMPAIGN, "quantity": item["quantity"]})
                UserEvent.objects.filter(pk=event.pk).update(created_at=occurred + timedelta(minutes=2))
        request.path = lead.source_path
        event = record_event(request, f"lead_{lead.source}_created", lead=lead, metadata={"demo_dataset": CAMPAIGN})
        UserEvent.objects.filter(pk=event.pk).update(created_at=lead.created_at)

    def handle_lead(self, lead, index, scenario, actor, assignee):
        sequence = 0

        def perform(operation, *, employee=assignee, **data):
            nonlocal sequence
            sequence += 1
            lead.refresh_from_db()
            return operation(lead_id=lead.pk, actor=employee, expected_version=lead.version,
                             idempotency_key=f"{CAMPAIGN}:{index}:{sequence}", **data)

        if scenario == "new":
            return
        perform(operations.assign_lead, employee=actor, assignee_id=assignee.pk)
        perform(operations.add_comment, text="Учебный пример. Проверить спецификацию, наличие и условия доставки; клиенту не звонить.")
        if scenario not in {"assigned", "canceled"}:
            perform(operations.change_status, status="in_progress")
            perform(operations.register_interaction, channel="phone", direction="outbound",
                    result="no_answer" if scenario == "in_progress" else "success",
                    description="Учебный контакт: попытка связи без ответа." if scenario == "in_progress" else "Учебный контакт: согласованы объём, адрес доставки и сроки комплектации.")
        if scenario in {"contacted", "qualified", "completed", "reopened"}:
            perform(operations.change_status, status="contacted")
        if scenario in {"qualified", "completed", "reopened"}:
            perform(operations.change_status, status="qualified")
            perform(operations.add_comment, text="Учебный пример: потребность и бюджет подтверждены, коммерческое предложение подготовлено.")
        if scenario in {"completed", "reopened"}:
            perform(operations.close_lead, status="completed", result=f"Учебный заказ DEMO-{index + 1:03d}: условия согласованы, заявка завершена.")
        if scenario == "canceled":
            perform(operations.close_lead, status="canceled", result="Учебный отказ: заказчик перенёс строительство на следующий сезон.")
        if scenario == "reopened":
            perform(operations.reopen_lead, reason="Учебное повторное обращение: нужна дополнительная партия для второго этапа монтажа.")
        if scenario not in {"completed", "canceled"}:
            perform(operations.set_next_action, next_action="Учебное напоминание: подготовить предложение и согласовать комплектацию.",
                    next_action_at=timezone.now() + (timedelta(minutes=20 + index) if index % 2 else timedelta(hours=3)))
