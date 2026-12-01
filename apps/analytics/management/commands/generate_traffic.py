import random
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.analytics.services import score_lead
from apps.catalog.models import Product
from apps.leads.management_service import initialize_lead
from apps.leads.models import Lead, LeadItem
from apps.tracking.models import PageVisit, UserEvent, Visitor

DEMO_PHONE = "+79990001122"
DEMO_EMAIL_DOMAIN = "demo.invalid"


class Command(BaseCommand):
    help = "Генерирует демонстрационный трафик и заявки за последние 7 дней (только для разработки)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Разрешить запуск при DEBUG=False (команда создаёт вымышленные заявки и события).",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError("Команда предназначена для разработки. При DEBUG=False добавьте --force.")

        products = list(Product.objects.filter(is_active=True))
        if not products:
            raise CommandError("Сначала загрузите каталог товаров!")

        self.stdout.write("Начинаем генерацию трафика за последние 7 дней...")
        now = timezone.now()

        def random_moment():
            return now - timedelta(days=random.randint(0, 7), hours=random.randint(0, 23), minutes=random.randint(0, 59))

        with transaction.atomic():
            visitors = [Visitor.objects.create() for _ in range(20)]

            paths = ["/", "/catalog/", "/about/", "/contacts/", "/delivery-payment/"]
            visits = [
                PageVisit.objects.create(
                    visitor=random.choice(visitors),
                    path=random.choice(paths),
                    status_code=200,
                    duration_ms=random.randint(100, 5000),
                )
                for _ in range(300)
            ]

            events = []
            for _ in range(150):
                product = random.choice(products)
                events.append(UserEvent.objects.create(
                    visitor=random.choice(visitors),
                    product=product,
                    event_type=random.choice([UserEvent.EventType.PRODUCT_VIEW, UserEvent.EventType.CART_ADD]),
                    path=f"/catalog/item/{product.slug}/",
                ))

            # auto_now_add ignores explicit values on create, so dates are shifted afterwards —
            # only for the rows created by this run.
            for model, rows in ((PageVisit, visits), (UserEvent, events)):
                for row in rows:
                    model.objects.filter(pk=row.pk).update(created_at=random_moment())

            for i in range(15):
                lead = Lead.objects.create(
                    visitor=random.choice(visitors),
                    source=random.choice([Lead.Source.CART, Lead.Source.PRODUCT, Lead.Source.CONTACT]),
                    status=Lead.Status.NEW,
                    fullname=f"Тестовый Клиент {i}",
                    phone_number=DEMO_PHONE,
                    email=f"client{i}@{DEMO_EMAIL_DOMAIN}",
                )
                Lead.objects.filter(pk=lead.pk).update(created_at=random_moment())
                lead.refresh_from_db()
                initialize_lead(lead)

                if lead.source in (Lead.Source.CART, Lead.Source.PRODUCT):
                    for _ in range(random.randint(1, 4)):
                        product = random.choice(products)
                        quantity = random.randint(1, 10)
                        LeadItem.objects.create(
                            lead=lead,
                            product=product,
                            product_name=product.name,
                            quantity=quantity,
                            product_price=product.price,
                            line_total=(product.price or 0) * quantity,
                        )

                # HTTP is handled by the persisted queue after this transaction commits.
                if settings.SCORING_BACKEND == "local":
                    score_lead(lead)

        self.stdout.write(self.style.SUCCESS("Трафик успешно сгенерирован! Обновите дашборд."))
        if settings.SCORING_BACKEND == "http":
            self.stdout.write("Скоринг новых заявок ожидает score_leads --pending или cron.")
