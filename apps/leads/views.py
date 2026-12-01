from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from .forms import LeadForm, ProductLeadForm
from .models import Lead
from .services import save_lead_form_state
from .submissions import SubmissionConflict, submit_lead


def _get_safe_next_url(request, fallback_url):
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
        return next_url
    return fallback_url


def _submit(request, *, source, scope, fallback, product=None):
    form = (ProductLeadForm if product else LeadForm)(request.POST)
    next_url = _get_safe_next_url(request, fallback)
    if form.is_valid():
        try:
            _, created = submit_lead(request, form, source, product=product)
        except SubmissionConflict as exc:
            return HttpResponse(str(exc), status=409, content_type="text/plain; charset=utf-8")
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Ваша заявка успешно отправлена." if created else "Эта заявка уже принята.")
            return redirect(next_url)
    save_lead_form_state(request, scope, form)
    messages.error(request, "Проверьте корректность заполнения формы. " + " ".join(form.non_field_errors()))
    return redirect(next_url)


@require_POST
def create_contact_lead_view(request):
    return _submit(request, source=Lead.Source.CONTACT, scope="contact", fallback=reverse("pages:home"))


@require_POST
def create_cart_lead_view(request):
    return _submit(request, source=Lead.Source.CART, scope="cart", fallback=reverse("shop:cart"))


@require_POST
def create_product_lead_view(request, product_id):
    product = get_object_or_404(Product.objects.select_related("category"), pk=product_id)
    return _submit(request, source=Lead.Source.PRODUCT, scope=f"product:{product.pk}",
                   fallback=product.get_absolute_url(), product=product)
