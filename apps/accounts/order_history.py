"""Customer-facing projection of leads, scoped strictly to the active profile."""
from decimal import Decimal

from django.db.models import Count, Q

from apps.leads.models import Lead


STATUS_LABELS = {
    Lead.Status.NEW: "Новая",
    Lead.Status.ASSIGNED: "Назначена менеджеру",
    Lead.Status.IN_PROGRESS: "В работе",
    Lead.Status.CONTACTED: "Обсуждение деталей",
    Lead.Status.QUALIFIED: "Согласование",
    Lead.Status.COMPLETED: "Реализована",
    Lead.Status.CANCELED: "Не реализована",
}
SOURCE_LABELS = {
    Lead.Source.CONTACT: "Обращение",
    Lead.Source.PRODUCT: "Заявка по товару",
    Lead.Source.CART: "Заявка из корзины",
}
CLOSED_STATUSES = (Lead.Status.COMPLETED, Lead.Status.CANCELED)
HISTORY_FILTERS = (("all", "Все"), ("open", "В работе"),
                   ("completed", "Реализованные"), ("canceled", "Не реализованные"))


def profile_leads(request):
    profile = getattr(request, "profile", None)
    if not request.user.is_authenticated or profile is None:
        return Lead.objects.none()
    return Lead.objects.filter(profile=profile, profile__user=request.user, profile__is_active=True)


def order_counts(queryset):
    return queryset.aggregate(
        all=Count("pk"),
        open=Count("pk", filter=~Q(status__in=CLOSED_STATUSES)),
        completed=Count("pk", filter=Q(status=Lead.Status.COMPLETED)),
        canceled=Count("pk", filter=Q(status=Lead.Status.CANCELED)),
    )


def present_order(lead, *, detail=False):
    """Only this allowlist reaches customer templates; no CRM events or notes."""
    items = list(lead.items.all())
    priced = [item for item in items if item.line_total is not None]
    result = {
        "id": lead.pk, "status": lead.status,
        "status_label": STATUS_LABELS.get(lead.status, "В работе"),
        "source_label": SOURCE_LABELS.get(lead.source, "Заявка"),
        "created_at": lead.created_at, "updated_at": lead.updated_at,
        "item_count": len(items), "quantity": sum(item.quantity for item in items),
        "known_amount": sum((item.line_total for item in priced), Decimal("0.00")),
        "has_priced_items": bool(priced), "has_unpriced_items": len(priced) < len(items),
        "preview": ", ".join(item.product_name for item in items[:2]),
        "more_items": max(0, len(items) - 2),
    }
    if detail:
        result.update(fullname=lead.fullname, email=lead.email, phone_number=lead.phone_number,
                      comment=lead.comment, items=[])
        for item in items:
            product = item.product
            snapshot = item.snapshot if isinstance(item.snapshot, dict) else {}
            attributes = snapshot.get("attributes", {})
            result["items"].append({
                "name": item.product_name, "category": item.category_name,
                "quantity": item.quantity, "price": item.product_price, "total": item.line_total,
                "attributes": list(attributes.items()) if isinstance(attributes, dict) else [],
                "url": product.get_absolute_url() if product and product.is_active and product.category.is_active else None,
            })
    return result
