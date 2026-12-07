from django.urls import path

from .views import (
    BUAAuditLogListView,
    BUADashboardView,
    BusinessUnitCopyView,
    BusinessUnitDetailView,
    BusinessUnitGroupDetailView,
    BusinessUnitGroupListCreateView,
    BusinessUnitListCreateView,
    EntityStatusTransitionView,
    SessionDisconnectView,
    SessionHeartbeatView,
)

urlpatterns = [
    path("dashboard/", BUADashboardView.as_view(), name="bua-dashboard"),
    path("groups/", BusinessUnitGroupListCreateView.as_view(), name="bua-groups"),
    path("groups/<uuid:group_id>/", BusinessUnitGroupDetailView.as_view(), name="bua-group-detail"),
    path("business-units/", BusinessUnitListCreateView.as_view(), name="bua-business-units"),
    path("business-units/copy/", BusinessUnitCopyView.as_view(), name="bua-business-unit-copy"),
    path("business-units/<uuid:bu_id>/", BusinessUnitDetailView.as_view(), name="bua-business-unit-detail"),
    path("sessions/heartbeat/", SessionHeartbeatView.as_view(), name="bua-session-heartbeat"),
    path("sessions/disconnect/", SessionDisconnectView.as_view(), name="bua-session-disconnect"),
    path(
        "entities/<str:entity_type>/<uuid:entity_id>/status/",
        EntityStatusTransitionView.as_view(),
        name="bua-entity-status",
    ),
    path("audit-logs/", BUAAuditLogListView.as_view(), name="bua-audit-logs"),
]
