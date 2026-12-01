from datetime import datetime, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone

from apps.analytics.models import PageDailyMetric, ProductDailyMetric
from apps.leads.models import LeadItem
from apps.tracking.models import PageVisit, UserEvent
from apps.tracking.privacy import PRIVATE_PATHS


class Command(BaseCommand):
    help = "Пересчитывает дневные агрегаты для аналитики"

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=str,
            help="Дата в формате YYYY-MM-DD. По умолчанию вчера.",
        )

    def handle(self, *args, **options):
        if options["date"]:
            try:
                target_date = datetime.strptime(options["date"], "%Y-%m-%d").date()
            except ValueError:
                raise CommandError("--date должен быть в формате YYYY-MM-DD.")
        else:
            target_date = timezone.localdate() - timedelta(days=1)

        self.stdout.write(self.style.NOTICE(f"Собираем агрегаты за {target_date}"))

        # delete + bulk_create for a day must be all-or-nothing; a concurrent run waits on the lock.
        with transaction.atomic():
            if connection.vendor == "postgresql":
                # Also serializes the first build, when no rows yet exist to lock.
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [8031, target_date.toordinal()])
            self.build_page_metrics(target_date)
            self.build_product_metrics(target_date)

        self.stdout.write(self.style.SUCCESS("Готово."))

    def build_page_metrics(self, target_date):
        PageDailyMetric.objects.filter(date=target_date).delete()

        private_paths = Q()
        for prefix in PRIVATE_PATHS:
            private_paths |= Q(path__istartswith=prefix)

        rows = (
            PageVisit.objects.filter(created_at__date=target_date)
            .exclude(private_paths)
            .values("path", "route_name")
            .annotate(
                hits=Count("id"),
                unique_visitors=Count("visitor", distinct=True),
                unique_users=Count("user", distinct=True),
                unique_profiles=Count("profile", distinct=True),
                avg_duration=Avg("duration_ms"),
            )
            .order_by()
        )

        objects = [
            PageDailyMetric(
                date=target_date,
                path=row["path"],
                route_name=row["route_name"] or "",
                hits=row["hits"] or 0,
                unique_visitors=row["unique_visitors"] or 0,
                unique_users=row["unique_users"] or 0,
                unique_profiles=row["unique_profiles"] or 0,
                avg_duration_ms=int(row["avg_duration"] or 0),
            )
            for row in rows
        ]

        PageDailyMetric.objects.bulk_create(objects, batch_size=1000)

    def build_product_metrics(self, target_date):
        ProductDailyMetric.objects.filter(date=target_date).delete()

        event_rows = (
            UserEvent.objects.filter(created_at__date=target_date, product__isnull=False)
            .values("product_id", "product__name", "product__category__name")
            .annotate(
                product_views=Count("id", filter=Q(event_type=UserEvent.EventType.PRODUCT_VIEW)),
                unique_view_visitors=Count(
                    "visitor",
                    filter=Q(event_type=UserEvent.EventType.PRODUCT_VIEW),
                    distinct=True,
                ),
                unique_view_profiles=Count(
                    "profile",
                    filter=Q(event_type=UserEvent.EventType.PRODUCT_VIEW),
                    distinct=True,
                ),
                cart_adds=Count("id", filter=Q(event_type=UserEvent.EventType.CART_ADD)),
                cart_removes=Count("id", filter=Q(event_type=UserEvent.EventType.CART_REMOVE)),
                favorite_adds=Count("id", filter=Q(event_type=UserEvent.EventType.FAVORITE_ADD)),
                favorite_removes=Count("id", filter=Q(event_type=UserEvent.EventType.FAVORITE_REMOVE)),
            )
            .order_by()
        )

        lead_rows = (
            LeadItem.objects.filter(lead__created_at__date=target_date, product__isnull=False)
            .values("product_id", "product__name", "product__category__name")
            .annotate(
                lead_items=Count("id"),
                lead_quantity=Sum("quantity"),
                lead_count=Count("lead_id", distinct=True),
            )
            .order_by()
        )

        lead_map = {row["product_id"]: row for row in lead_rows}
        event_map = {row["product_id"]: row for row in event_rows}

        objects = []
        for product_id in event_map.keys() | lead_map.keys():
            row = event_map.get(product_id, {})
            lead_data = lead_map.get(product_id, {})
            identity = row or lead_data
            objects.append(
                ProductDailyMetric(
                    date=target_date,
                    product_id=product_id,
                    product_name=identity["product__name"],
                    category_name=identity["product__category__name"] or "",
                    product_views=row.get("product_views", 0) or 0,
                    unique_view_visitors=row.get("unique_view_visitors", 0) or 0,
                    unique_view_profiles=row.get("unique_view_profiles", 0) or 0,
                    cart_adds=row.get("cart_adds", 0) or 0,
                    cart_removes=row.get("cart_removes", 0) or 0,
                    favorite_adds=row.get("favorite_adds", 0) or 0,
                    favorite_removes=row.get("favorite_removes", 0) or 0,
                    lead_items=lead_data.get("lead_items", 0) or 0,
                    lead_quantity=lead_data.get("lead_quantity", 0) or 0,
                    lead_count=lead_data.get("lead_count", 0) or 0,
                )
            )

        ProductDailyMetric.objects.bulk_create(objects, batch_size=1000)
