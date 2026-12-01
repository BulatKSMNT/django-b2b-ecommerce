from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.deprecation import MiddlewareMixin

from apps.tracking.services import get_client_ip
from .models import PublicRequestBucket


class PublicRateLimitMiddleware(MiddlewareMixin):
    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method != "POST":
            return None
        name = request.resolver_match.view_name
        scope = {
            "login": "login", "accounts:signup": "signup", "password_reset": "password_reset",
            "leads:create_contact": "lead", "leads:create_product": "lead", "leads:create_cart": "lead",
            "api:lead-contact": "lead",
        }.get(name)
        if scope is None:
            return None
        limit = settings.PUBLIC_REQUEST_LIMITS[scope]
        now = timezone.now()
        window = int(now.timestamp()) // 60
        key = salted_hmac("public-rate-limit", f"{scope}:{get_client_ip(request)}:{window}", algorithm="sha256").hexdigest()
        with transaction.atomic():
            bucket, _ = PublicRequestBucket.objects.get_or_create(
                key=key, defaults={"expires_at": now + timedelta(minutes=2)})
            bucket = PublicRequestBucket.objects.select_for_update().get(pk=bucket.pk)
            allowed = bucket.attempts < limit
            if allowed:
                bucket.attempts += 1
                bucket.save(update_fields=["attempts"])
        if not allowed:
            response = JsonResponse({"detail": "Слишком много запросов. Повторите через минуту."}, status=429)
            response["Retry-After"] = str(60 - int(now.timestamp()) % 60)
            return response
        return None
