from django.urls import path

from .views import (
    BUAAuditLogListView,
    BUADashboardView,
    EntityStatusTransitionView,
    SessionDisconnectView,
    SessionHeartbeatView,
)

urlpatterns = [
    path("dashboard/", BUADashboardView.as_view(), name="bua-dashboard"),
    path("sessions/heartbeat/", SessionHeartbeatView.as_view(), name="bua-session-heartbeat"),
    path("sessions/disconnect/", SessionDisconnectView.as_view(), name="bua-session-disconnect"),
    path(
        "entities/<str:entity_type>/<uuid:entity_id>/status/",
        EntityStatusTransitionView.as_view(),
        name="bua-entity-status",
    ),
    path("audit-logs/", BUAAuditLogListView.as_view(), name="bua-audit-logs"),
]
