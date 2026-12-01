"""Atomic public intake. The receipt and its lead commit together."""
import json
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.shop.services import clear_cart, get_cart_data
from apps.tracking.models import UserEvent
from apps.tracking.services import get_client_ip, record_event
from .models import Lead, LeadSubmission
from .services import create_cart_lead_from_cart_data, create_contact_lead, create_product_lead


class SubmissionConflict(Exception):
    pass


@transaction.atomic
def submit_lead(request, form, source, *, product=None):
    payload = {name: str(form.cleaned_data.get(name, "")) for name in
               ("fullname", "phone_number", "email", "comment", "agree_to_policy")}
    profile = getattr(request, "profile", None)
    payload.update(source=source, profile_id=profile.pk if profile else None, product_id=product.pk if product else None,
                   quantity=form.cleaned_data.get("quantity", 1))
    fingerprint = salted_hmac("lead-payload", json.dumps(payload, sort_keys=True), algorithm="sha256").hexdigest()
    token = form.cleaned_data.get("submission_id")
    identity = f"user:{request.user.pk}" if request.user.is_authenticated else f"ip:{get_client_ip(request)}"
    key = salted_hmac("lead-submission", f"{identity}:{token or fingerprint}", algorithm="sha256").hexdigest()
    receipt, created = LeadSubmission.objects.get_or_create(key=key, defaults={"request_hash": fingerprint})
    receipt = LeadSubmission.objects.select_for_update().get(pk=receipt.pk)
    if not created:
        if receipt.request_hash != fingerprint:
            raise SubmissionConflict("Эта форма уже отправлена с другими данными. Обновите страницу.")
        # Legacy API clients without a UUID get a five-minute content deduplication window.
        if token or receipt.created_at >= timezone.now() - timedelta(minutes=5):
            if receipt.lead_id is None:
                raise SubmissionConflict("Эта отправка уже обработана. Обновите страницу.")
            return receipt.lead, False

    if source == Lead.Source.CART:
        cart = get_cart_data(request)
        if not cart["items"]:
            raise ValidationError("Нельзя отправить заявку из пустой корзины.")
        if any(not line["product"].is_active or not line["product"].category.is_active for line in cart["items"]):
            raise ValidationError("Удалите недоступные товары из корзины перед отправкой заявки.")
        lead = create_cart_lead_from_cart_data(request, form, cart)
        event = UserEvent.EventType.LEAD_CART_CREATED
        clear_cart(request)
    elif source == Lead.Source.PRODUCT:
        if not product.is_active or not product.category.is_active:
            raise ValidationError("Этот товар или его категория сняты с продажи.")
        lead = create_product_lead(request, form, product, quantity=payload["quantity"])
        event = UserEvent.EventType.LEAD_PRODUCT_CREATED
    else:
        lead = create_contact_lead(request, form)
        event = UserEvent.EventType.LEAD_CONTACT_CREATED
    record_event(request, event, lead=lead, product=product,
                 metadata={"quantity": payload["quantity"]} if product else {})
    receipt.lead = lead
    receipt.created_at = timezone.now()
    receipt.save(update_fields=["lead", "created_at"])
    return lead, True
