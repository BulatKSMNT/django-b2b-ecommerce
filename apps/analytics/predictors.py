from datetime import timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from apps.leads.models import Lead
from apps.tracking.models import PageVisit, UserEvent


FREE_EMAIL_DOMAINS = {
    "gmail.com",
    "yandex.ru",
    "ya.ru",
    "mail.ru",
    "bk.ru",
    "list.ru",
    "inbox.ru",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "icloud.com",
    "rambler.ru",
}

#Heuristic Model (Эвристическая модель) или Rule-based Expert System (Экспертная система на основе правил).
def _get_email_domain(email: str) -> str:
    if "@" not in (email or ""):
        return ""
    return email.split("@", 1)[1].strip().lower()


def _get_actor_filter_for_lead(lead: Lead):
    if lead.profile_id:
        return Q(profile_id=lead.profile_id)

    if getattr(lead, "visitor_id", None):
        return Q(visitor_id=lead.visitor_id, profile__isnull=True)

    return None


def _get_lead_filter_for_previous_leads(lead: Lead):
    if lead.profile_id:
        return Q(profile_id=lead.profile_id)

    if getattr(lead, "visitor_id", None):
        return Q(visitor_id=lead.visitor_id, profile__isnull=True)

    return None


def build_lead_features(lead: Lead) -> dict:
    created_at = lead.created_at
    since_24h = created_at - timedelta(hours=24)
    since_7d = created_at - timedelta(days=7)
    since_30d = created_at - timedelta(days=30)
    since_90d = created_at - timedelta(days=90)

    items = list(lead.items.select_related("product", "product__category").all())
    requested_product_ids = [item.product_id for item in items if item.product_id]

    actor_filter = _get_actor_filter_for_lead(lead)
    previous_leads_filter = _get_lead_filter_for_previous_leads(lead)

    page_visits_24h = 0
    page_visits_7d = 0
    product_views_7d = 0
    cart_adds_7d = 0
    favorite_adds_7d = 0
    viewed_requested_products_7d = 0
    previous_leads_90d = 0
    previous_leads_30d = 0

    if actor_filter is not None:
        page_visits_24h = PageVisit.objects.filter(
            actor_filter,
            created_at__gte=since_24h,
            created_at__lte=created_at,
        ).count()

        page_visits_7d = PageVisit.objects.filter(
            actor_filter,
            created_at__gte=since_7d,
            created_at__lte=created_at,
        ).count()

        event_qs_7d = UserEvent.objects.filter(
            actor_filter,
            created_at__gte=since_7d,
            created_at__lte=created_at,
        )

        product_views_7d = event_qs_7d.filter(
            event_type=UserEvent.EventType.PRODUCT_VIEW
        ).count()

        cart_adds_7d = event_qs_7d.filter(
            event_type=UserEvent.EventType.CART_ADD
        ).count()

        favorite_adds_7d = event_qs_7d.filter(
            event_type=UserEvent.EventType.FAVORITE_ADD
        ).count()

        if requested_product_ids:
            viewed_requested_products_7d = event_qs_7d.filter(
                event_type=UserEvent.EventType.PRODUCT_VIEW,
                product_id__in=requested_product_ids,
            ).count()

    if previous_leads_filter is not None:
        previous_leads_90d = Lead.objects.filter(
            previous_leads_filter,
            created_at__gte=since_90d,
            created_at__lt=created_at,
        ).exclude(pk=lead.pk).count()

        previous_leads_30d = Lead.objects.filter(
            previous_leads_filter,
            created_at__gte=since_30d,
            created_at__lt=created_at,
        ).exclude(pk=lead.pk).count()

    comment_length = len((lead.comment or "").strip())
    email_domain = _get_email_domain(lead.email)
    is_business_email = bool(email_domain) and email_domain not in FREE_EMAIL_DOMAINS

    items_count = len(items)
    total_quantity = sum(item.quantity for item in items)
    total_amount = sum((item.line_total or Decimal("0.00")) for item in items)
    has_unpriced_items = any(item.product_price is None for item in items)
    has_items = items_count > 0

    has_utm = any(
        [
            lead.utm_source,
            lead.utm_medium,
            lead.utm_campaign,
            lead.utm_term,
            lead.utm_content,
        ]
    )

    return {
        "source": lead.source,
        "status": lead.status,
        "has_profile": bool(lead.profile_id),
        "has_visitor": bool(getattr(lead, "visitor_id", None)),
        "has_items": has_items,
        "items_count": items_count,
        "total_quantity": total_quantity,
        "total_amount": float(total_amount),
        "has_unpriced_items": has_unpriced_items,
        "comment_length": comment_length,
        "is_business_email": is_business_email,
        "email_domain": email_domain,
        "page_visits_24h": page_visits_24h,
        "page_visits_7d": page_visits_7d,
        "product_views_7d": product_views_7d,
        "cart_adds_7d": cart_adds_7d,
        "favorite_adds_7d": favorite_adds_7d,
        "viewed_requested_products_7d": viewed_requested_products_7d,
        "previous_leads_30d": previous_leads_30d,
        "previous_leads_90d": previous_leads_90d,
        "has_utm": has_utm,
        "requested_product_ids_count": len(requested_product_ids),
    }


def score_lead_features(features: dict) -> dict:
    """Compatibility entrypoint backed by the shared, versioned rule engine."""
    from shared.lead_scoring.engine import calculate_score
    return calculate_score(features)
