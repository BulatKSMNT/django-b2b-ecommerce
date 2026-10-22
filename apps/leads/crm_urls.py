from django.urls import path

from .crm_views import page

app_name = "crm"
urlpatterns = [
    path("", page, {"page_name": "dashboard"}, name="dashboard"),
    path("leads/", page, {"page_name": "lead_list"}, name="lead_list"),
    path("queue/", page, {"page_name": "queue"}, name="queue"),
    path("leads/<int:lead_id>/", page, {"page_name": "lead_detail"}, name="lead_detail"),
    path("team/", page, {"page_name": "team"}, name="team"),
    path("notifications/", page, {"page_name": "notifications"}, name="notifications"),
    path("settings/sla/", page, {"page_name": "sla_settings"}, name="sla_settings"),
]
