from django.core.management.base import BaseCommand

from apps.leads.models import Lead
from apps.analytics.models import PageDailyMetric
from apps.tracking.models import PageVisit, ProductView, UserEvent
from apps.tracking.privacy import is_private_path, sanitize_metadata, sanitize_query_string, sanitize_url


class Command(BaseCommand):
    help = "Redact sensitive URLs already stored in tracking/lead attribution (dry run by default)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        changed = 0
        # Auth paths should never be analytics dimensions. Deleting these rows also
        # avoids collisions when several token paths would become one redacted key.
        removed_metrics = 0
        for metric in PageDailyMetric.objects.only("pk", "path").iterator(chunk_size=500):
            if is_private_path(metric.path):
                removed_metrics += 1
                if options["apply"]:
                    PageDailyMetric.objects.filter(pk=metric.pk).delete()
        for model, fields in (
            (PageVisit, {"path": sanitize_url, "full_path": sanitize_url,
                         "referer": sanitize_url, "query_string": sanitize_query_string}),
            (ProductView, {"last_path": sanitize_url}),
            (UserEvent, {"path": sanitize_url, "metadata": sanitize_metadata}),
            (Lead, {"source_path": sanitize_url, "referer": sanitize_url}),
        ):
            for row in model.objects.only("pk", *fields).iterator(chunk_size=500):
                updates = {name: clean(getattr(row, name)) for name, clean in fields.items()}
                updates = {name: value for name, value in updates.items() if value != getattr(row, name)}
                if updates:
                    changed += 1
                    if options["apply"]:
                        model.objects.filter(pk=row.pk).update(**updates)
        self.stdout.write(f"{'Redacted' if options['apply'] else 'Would redact'} rows: {changed}")
        self.stdout.write(f"Private daily metric rows: {removed_metrics}; apply={options['apply']}")
