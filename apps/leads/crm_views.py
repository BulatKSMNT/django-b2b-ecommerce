"""Protected HTML shells; all reads and mutations use the existing CRM API."""
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET

from apps.accounts.access import require_supervisor
from apps.accounts.models import EmployeeProfile
from .access import visible_leads
from .crm_services import current_employee
from .models import Lead


@login_required
@never_cache
@ensure_csrf_cookie
@require_GET
def page(request, page_name, lead_id=None):
    employee = current_employee(request.user)
    if page_name in {"team", "sla_settings"}:
        require_supervisor(request.user)
    if lead_id is not None:
        get_object_or_404(visible_leads(request.user, Lead.objects.only("pk")), pk=lead_id)
    config = {
        "page": page_name, "lead_id": lead_id,
        "api_base": reverse("api:crm:me").removesuffix("me/"),
        "login_url": reverse("login") + "?" + urlencode({"next": request.get_full_path()}),
        "urls": {name: reverse(f"crm:{name}") for name in (
            "dashboard", "lead_list", "queue", "team", "notifications", "sla_settings",
        )},
    }
    config["urls"]["lead_detail"] = reverse("crm:lead_detail", args=[0])
    return render(request, f"crm/{page_name}.html", {
        "crm_config": config, "crm_employee": employee,
        "crm_user_name": request.user.get_full_name() or request.user.username,
        "crm_role_label": EmployeeProfile.Role(employee["role"]).label,
    })
