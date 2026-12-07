"""bua/views.py — Phase 1 Business Unit Administration Dashboard & Session APIs."""
from __future__ import annotations

import uuid
from collections import defaultdict

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEvent
from licensing.models import ClientOrganization

from .models import (
    AuditEntityType,
    AuditResult,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitGroup,
    Domain,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
)
from .permissions import (
    CanAdministerBUA,
    CanViewBUAAudit,
    CanViewBUADashboard,
    is_platform_admin,
    scope_business_units_for_user,
    scope_domains_for_user,
    scope_groups_for_user,
    user_capability_map,
)
from .serializers import (
    BUAAuditLogSerializer,
    BusinessUnitGroupNodeSerializer,
    DomainNodeSerializer,
    SessionDisconnectSerializer,
    SessionHeartbeatSerializer,
    StatusTransitionSerializer,
)
from .services import (
    ActiveOperatorsBlockingOfflineError,
    ConnectionBlockedError,
    disconnect_operator_session,
    get_active_operator_counts,
    get_or_create_domain_for_organization,
    heartbeat_operator_session,
    record_bua_audit,
    sweep_stale_sessions,
    transition_connection_status,
)


def _resolve_target_domain(request, explicit_org_id=None) -> Domain | None:
    """Resolve the active organization's Domain strictly obeying tenant isolation."""
    user = request.user
    org_param = explicit_org_id or request.query_params.get("organization_id")

    if is_platform_admin(user):
        if org_param:
            try:
                org_uuid = uuid.UUID(str(org_param))
            except ValueError:
                return None
            org = ClientOrganization.objects.filter(id=org_uuid).first()
            if not org:
                return None
            return get_or_create_domain_for_organization(org)

        if user.organization_id:
            return get_or_create_domain_for_organization(user.organization)

        first_org = ClientOrganization.objects.order_by("name").first()
        return get_or_create_domain_for_organization(first_org) if first_org else None

    if not user.organization_id:
        return None
    if org_param and str(org_param) != str(user.organization_id):
        raise PermissionDenied("Cannot access another organization's Domain.")
    return get_or_create_domain_for_organization(user.organization)


class BUADashboardView(APIView):
    """
    Hierarchical Business Unit Administration dashboard endpoint.

    Ordering rules:
      1. Domain first
      2. Business Unit Groups alphabetically (or custom sort param)
      3. Business Units alphabetically within their groups
    """

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        if domain is None:
            return Response(
                {"detail": "No organization Domain available for this user."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Sweep stale operator sessions before computing live counts
        sweep_stale_sessions(domain=domain)

        # Cross-org audit visibility when platform_admin views another org's Domain
        if is_platform_admin(request.user) and request.user.organization_id != domain.organization_id:
            record_bua_audit(
                entity_type=AuditEntityType.DOMAIN,
                entity_id=str(domain.id),
                entity_code=domain.code,
                action_code="CROSS_ORG_VIEW",
                action_description="Platform administrator viewed organization BUA dashboard",
                operator=request.user,
                domain=domain,
                request=request,
                central_event=AuditEvent.BUA_CROSS_ORG_ACCESS,
            )

        search = (request.query_params.get("search") or "").strip()
        group_type_filter = (request.query_params.get("group_type") or "").strip().upper()
        status_filter = (request.query_params.get("status") or "").strip().upper()
        sync_filter = (request.query_params.get("sync_required") or "").strip().lower()
        ordering = (request.query_params.get("ordering") or "alpha").strip()

        try:
            page = max(1, int(request.query_params.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size", 25))))
        except (TypeError, ValueError):
            page_size = 25

        # Scoped groups and business units
        all_groups_qs = scope_groups_for_user(request.user, domain=domain)
        all_units_qs = scope_business_units_for_user(request.user, domain=domain)

        # Total BU counts per group (always reflects true membership vs 100 cap regardless of filter)
        group_bu_totals = {
            row["group_id"]: row["cnt"]
            for row in BusinessUnit.objects.filter(domain=domain)
            .values("group_id")
            .annotate(cnt=Count("id"))
        }

        filtered_units_qs = all_units_qs
        if group_type_filter in GroupType.values:
            filtered_units_qs = filtered_units_qs.filter(group__group_type=group_type_filter)
        if status_filter:
            filtered_units_qs = filtered_units_qs.filter(connection_status=status_filter)
        if sync_filter in ("true", "1"):
            filtered_units_qs = filtered_units_qs.filter(sync_required=True)
        elif sync_filter in ("false", "0"):
            filtered_units_qs = filtered_units_qs.filter(sync_required=False)

        if search:
            filtered_units_qs = filtered_units_qs.filter(
                Q(code__icontains=search)
                | Q(name__icontains=search)
                | Q(group__name__icontains=search)
                | Q(group__code__icontains=search)
                | Q(last_action_code__icontains=search)
                | Q(last_action_comment__icontains=search)
            )

        if ordering == "-name":
            filtered_units_qs = filtered_units_qs.order_by("-code", "-name")
        elif ordering == "status":
            filtered_units_qs = filtered_units_qs.order_by("connection_status", "code", "name")
        else:
            filtered_units_qs = filtered_units_qs.order_by("code", "name")

        filtered_units = list(filtered_units_qs)
        units_by_group = defaultdict(list)
        matched_group_ids_from_units = set()
        for bu in filtered_units:
            units_by_group[bu.group_id].append(bu)
            matched_group_ids_from_units.add(bu.group_id)

        groups_qs = all_groups_qs
        if group_type_filter in GroupType.values:
            groups_qs = groups_qs.filter(group_type=group_type_filter)

        if search or status_filter or sync_filter in ("true", "1", "false", "0"):
            group_direct_q = Q(id__in=matched_group_ids_from_units)
            # Also match empty/matching groups when searching or filtering directly on group properties
            direct_match_q = Q()
            if search:
                direct_match_q &= (
                    Q(name__icontains=search)
                    | Q(code__icontains=search)
                    | Q(last_action_comment__icontains=search)
                )
            if status_filter:
                direct_match_q &= Q(connection_status=status_filter)
            if sync_filter in ("true", "1"):
                direct_match_q &= Q(sync_required=True)
            elif sync_filter in ("false", "0"):
                direct_match_q &= Q(sync_required=False)
            groups_qs = groups_qs.filter(group_direct_q | direct_match_q).distinct()

        if ordering == "-name":
            groups_qs = groups_qs.order_by("-name", "-code")
        elif ordering == "status":
            groups_qs = groups_qs.order_by("connection_status", "name", "code")
        else:
            groups_qs = groups_qs.order_by("name", "code")

        total_groups_filtered = groups_qs.count()
        offset = (page - 1) * page_size
        paged_groups = list(groups_qs[offset : offset + page_size])

        paged_group_ids = [g.id for g in paged_groups]
        paged_bu_ids = [bu.id for gid in paged_group_ids for bu in units_by_group.get(gid, [])]

        domain_counts, group_counts, bu_counts = get_active_operator_counts(
            domain_ids=[domain.id],
            group_ids=paged_group_ids,
            bu_ids=paged_bu_ids,
        )

        capabilities = user_capability_map(request.user)
        serializer_ctx = {
            "domain_counts": domain_counts,
            "group_counts": group_counts,
            "bu_counts": bu_counts,
            "group_bu_totals": group_bu_totals,
            "units_by_group": units_by_group,
            "capabilities": capabilities,
        }

        # Summary metrics across all visible entities in this Domain
        summary_units = list(all_units_qs)
        organizations = []
        if is_platform_admin(request.user):
            organizations = [
                {"id": str(org.id), "name": org.name, "code": org.code}
                for org in ClientOrganization.objects.filter(is_active=True).order_by("name")
            ]
        elif request.user.organization_id:
            org = request.user.organization
            organizations = [{"id": str(org.id), "name": org.name, "code": org.code}]

        return Response(
            {
                "organizations": organizations,
                "selected_organization_id": str(domain.organization_id),
                "max_business_units_per_group": MAX_BUSINESS_UNITS_PER_GROUP,
                "permissions": capabilities,
                "domain": DomainNodeSerializer(domain, context=serializer_ctx).data,
                "groups": BusinessUnitGroupNodeSerializer(
                    paged_groups, many=True, context=serializer_ctx
                ).data,
                "pagination": {
                    "page": page,
                    "page_size": page_size,
                    "total_groups": total_groups_filtered,
                    "total_pages": max(1, (total_groups_filtered + page_size - 1) // page_size),
                },
                "summary": {
                    "total_groups": all_groups_qs.count(),
                    "total_business_units": len(summary_units),
                    "live_units": sum(1 for u in summary_units if u.group.group_type == GroupType.LIVE),
                    "store_units": sum(1 for u in summary_units if u.group.group_type == GroupType.STORE),
                    "packed_store_units": sum(
                        1 for u in summary_units if u.group.group_type == GroupType.PACKED_STORE
                    ),
                    "online_units": sum(1 for u in summary_units if u.connection_status == "ONLINE"),
                    "going_offline_units": sum(
                        1 for u in summary_units if u.connection_status == "GOING_OFFLINE"
                    ),
                    "offline_units": sum(1 for u in summary_units if u.connection_status == "OFFLINE"),
                    "sync_required_count": sum(1 for u in summary_units if u.sync_required)
                    + (1 if domain.sync_required else 0),
                    "domain_active_operators": domain_counts.get(domain.id, 0),
                },
            }
        )


class SessionHeartbeatView(APIView):
    """Register or refresh an operator's active connection to BUA or a Business Unit."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def post(self, request):
        serializer = SessionHeartbeatSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            domain = _resolve_target_domain(request, explicit_org_id=data.get("organization_id"))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        if domain is None:
            return Response({"detail": "Domain not found."}, status=status.HTTP_404_NOT_FOUND)

        bu = None
        if data.get("business_unit_id"):
            bu = BusinessUnit.objects.select_related("group", "domain").filter(
                id=data["business_unit_id"]
            ).first()
            if not bu:
                return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            session = heartbeat_operator_session(
                user=request.user,
                session_key=data["session_key"],
                domain=domain,
                business_unit=bu,
            )
        except ConnectionBlockedError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)

        domain_counts, _, bu_counts = get_active_operator_counts(
            domain_ids=[domain.id],
            group_ids=[],
            bu_ids=[bu.id] if bu else [],
        )
        return Response(
            {
                "session_id": str(session.id),
                "session_scope": session.session_scope,
                "domain_active_operators": domain_counts.get(domain.id, 0),
                "business_unit_active_operators": bu_counts.get(bu.id, 0) if bu else None,
            }
        )


class SessionDisconnectView(APIView):
    """Close an operator's active session for BUA or a specific Business Unit."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def post(self, request):
        serializer = SessionDisconnectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        domain = None
        if data.get("organization_id"):
            try:
                domain = _resolve_target_domain(request, explicit_org_id=data["organization_id"])
            except PermissionDenied as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        bu = None
        if data.get("business_unit_id"):
            bu = BusinessUnit.objects.filter(id=data["business_unit_id"]).first()

        closed = disconnect_operator_session(
            user=request.user,
            session_key=data["session_key"],
            domain=domain,
            business_unit=bu,
        )
        return Response({"disconnected_sessions": closed})


class EntityStatusTransitionView(APIView):
    """Transition Domain, Group, or Business Unit between Online, Going Offline, and Offline."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, entity_type: str, entity_id):
        serializer = StatusTransitionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        et = entity_type.upper()
        if et == AuditEntityType.DOMAIN:
            entity = scope_domains_for_user(request.user).filter(id=entity_id).first()
        elif et == AuditEntityType.GROUP:
            entity = scope_groups_for_user(request.user).filter(id=entity_id).first()
        elif et == AuditEntityType.BUSINESS_UNIT:
            entity = scope_business_units_for_user(request.user).filter(id=entity_id).first()
        else:
            return Response({"detail": "Invalid entity type."}, status=status.HTTP_400_BAD_REQUEST)

        if entity is None:
            return Response({"detail": "Entity not found or not authorized."}, status=status.HTTP_404_NOT_FOUND)

        try:
            updated = transition_connection_status(
                entity=entity,
                entity_type=et,
                target_status=data["status"],
                actor=request.user,
                comment=data.get("comment", ""),
                force_disconnect=data.get("force_disconnect", False),
                request=request,
            )
        except ActiveOperatorsBlockingOfflineError as exc:
            record_bua_audit(
                entity_type=et,
                entity_id=str(entity.id),
                entity_code=entity.code,
                action_code="STATUS_OFFLINE_BLOCKED",
                action_description=str(exc),
                operator=request.user,
                domain=entity if et == AuditEntityType.DOMAIN else entity.domain,
                comment=data.get("comment", ""),
                result=AuditResult.BLOCKED,
                request=request,
            )
            return Response(
                {
                    "detail": str(exc),
                    "active_operators": exc.active_count,
                    "requires_going_offline_or_force": True,
                },
                status=status.HTTP_409_CONFLICT,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "id": str(updated.id),
                "entity_type": et,
                "status": updated.connection_status,
                "status_display": updated.get_connection_status_display(),
                "action_code": updated.last_action_code,
                "comment": updated.last_action_comment,
            }
        )


class BUAAuditLogListView(APIView):
    """Read-only tenant-scoped audit history for BUA actions."""

    permission_classes = [IsAuthenticated, CanViewBUAAudit]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        if domain is None:
            return Response({"count": 0, "results": []})

        qs = BUAAuditLog.objects.filter(domain=domain)
        entity_id = request.query_params.get("entity_id")
        if entity_id:
            qs = qs.filter(entity_id=entity_id)
        entity_type = (request.query_params.get("entity_type") or "").strip().upper()
        if entity_type:
            qs = qs.filter(entity_type=entity_type)

        entries = list(qs[:50])
        return Response(
            {
                "count": qs.count(),
                "results": BUAAuditLogSerializer(entries, many=True).data,
            }
        )
