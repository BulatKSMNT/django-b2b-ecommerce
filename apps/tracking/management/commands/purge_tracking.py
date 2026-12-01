from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.tracking.models import PageVisit, ProductView, UserEvent, Visitor


class Command(BaseCommand):
    help = "Remove expired raw tracking data; preserve leads, CRM history and daily aggregates."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        days = settings.TRACKING_RETENTION_DAYS
        if days < 90:
            raise CommandError("TRACKING_RETENTION_DAYS must be at least 90 (scoring history window).")
        cutoff = timezone.now() - timedelta(days=days)
        for queryset in (PageVisit.objects.filter(created_at__lt=cutoff),
                         UserEvent.objects.filter(created_at__lt=cutoff),
                         ProductView.objects.filter(last_viewed_at__lt=cutoff)):
            count = queryset.count()
            if options["apply"]:
                while ids := list(queryset.values_list("pk", flat=True)[:1000]):
                    queryset.model.objects.filter(pk__in=ids).delete()
            self.stdout.write(f"{queryset.model.__name__}: {count}; apply={options['apply']}")
        visitors = Visitor.objects.filter(last_seen_at__lt=cutoff, user__isnull=True,
            page_visits__isnull=True, events__isnull=True, product_views__isnull=True, leads__isnull=True)
        if options["apply"]:
            visitors.delete()
