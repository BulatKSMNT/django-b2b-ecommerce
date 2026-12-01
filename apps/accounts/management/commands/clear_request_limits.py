from django.core.management.base import BaseCommand
from django.utils import timezone
from apps.accounts.models import PublicRequestBucket


class Command(BaseCommand):
    help = "Remove expired public request rate-limit buckets."

    def handle(self, *args, **options):
        count, _ = PublicRequestBucket.objects.filter(expires_at__lt=timezone.now()).delete()
        self.stdout.write(f"Expired buckets removed: {count}")
