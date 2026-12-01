from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.leads.models import LeadItem
from .order_history import CLOSED_STATUSES, HISTORY_FILTERS, order_counts, present_order, profile_leads
from .services import get_available_profiles


def breadcrumbs():
    return [{"title": "Главная", "url": reverse("pages:home")},
            {"title": "Личный кабинет", "url": reverse("accounts:dashboard")}]


@never_cache
@login_required
@require_GET
def order_list(request):
    queryset = profile_leads(request)
    counts = order_counts(queryset)
    status = request.GET.get("status", "all")
    if status not in dict(HISTORY_FILTERS):
        status = "all"
    if status == "open":
        queryset = queryset.exclude(status__in=CLOSED_STATUSES)
    elif status != "all":
        queryset = queryset.filter(status=status)

    query = request.GET.get("q", "").strip()[:120]
    if query:
        matching_items = LeadItem.objects.filter(product_name__icontains=query).values("lead_id")
        search = Q(pk__in=matching_items)
        number = query.removeprefix("#").strip()
        if number.isascii() and number.isdigit() and 0 < int(number) <= 2**63 - 1:
            search |= Q(pk=int(number))
        queryset = queryset.filter(search)

    queryset = queryset.order_by("-created_at", "-pk").prefetch_related("items")
    page = Paginator(queryset, 12).get_page(request.GET.get("page"))
    return render(request, "accounts/order_list.html", {
        "orders": [present_order(lead) for lead in page], "page_obj": page,
        "order_counts": counts, "search_query": query, "status_filter": status,
        "tabs": [{"value": value, "label": label, "count": counts[value]} for value, label in HISTORY_FILTERS],
        "profiles": get_available_profiles(request.user),
        "breadcrumbs": [*breadcrumbs(), {"title": "Мои заявки", "url": None}],
    })


@never_cache
@login_required
@require_GET
def order_detail(request, pk):
    if pk > 2**63 - 1:
        raise Http404
    items = LeadItem.objects.select_related("product__category").order_by("id")
    lead = get_object_or_404(profile_leads(request).prefetch_related(Prefetch("items", queryset=items)), pk=pk)
    return render(request, "accounts/order_detail.html", {
        "order": present_order(lead, detail=True),
        "breadcrumbs": [*breadcrumbs(), {"title": "Мои заявки", "url": reverse("accounts:order_list")},
                        {"title": f"Заявка №{lead.pk}", "url": None}],
    })
