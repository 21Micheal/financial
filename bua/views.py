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
    AccountReference,
    AddressDesignation,
    AddressRecord,
    AuditEntityType,
    AuditResult,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitGroup,
    BusinessUnitOperationLock,
    CurrencyCode,
    CurrencyDailyRate,
    CurrencyPeriodRate,
    DataAccessGroup,
    Domain,
    FinancialCalendar,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
    PaymentMethod,
    PaymentTermsGroup,
)
from .permissions import (
    CanAdministerBUA,
    CanViewBUAAudit,
    CanViewBUADashboard,
    is_bua_admin,
    is_platform_admin,
    scope_business_units_for_user,
    scope_domains_for_user,
    scope_groups_for_user,
    user_capability_map,
)
from .serializers import (
    AccountReferenceCreateSerializer,
    AccountReferenceSerializer,
    AddressRecordSerializer,
    BUAAuditLogSerializer,
    BusinessUnitAmendSerializer,
    BusinessUnitCopySerializer,
    BusinessUnitCreateSerializer,
    BusinessUnitDetailSerializer,
    BusinessUnitGroupAmendSerializer,
    BusinessUnitGroupCreateSerializer,
    BusinessUnitGroupNodeSerializer,
    BusinessUnitNodeSerializer,
    BusinessUnitSetupPayloadSerializer,
    BUSSCControlSerializer,
    BusinessUnitAccessGrantInputSerializer,
    CurrencyCodeCreateSerializer,
    CurrencyCodeSerializer,
    CurrencyDailyRateCreateSerializer,
    CurrencyDailyRateSerializer,
    CurrencyPeriodRateCreateSerializer,
    CurrencyPeriodRateSerializer,
    DataAccessGroupCreateSerializer,
    DataAccessGroupMemberInputSerializer,
    DataAccessGroupUpdateSerializer,
    DomainNodeSerializer,
    FinancialCalendarCreateSerializer,
    FinancialCalendarSerializer,
    OperationLockAcquireSerializer,
    PaymentMethodSerializer,
    PaymentTermsGroupSerializer,
    SessionDisconnectSerializer,
    SessionHeartbeatSerializer,
    StatusTransitionSerializer,
    serialize_bu_data_access_context,
    serialize_bu_name_and_addresses,
    serialize_currency_values_1_to_3,
    serialize_data_access_group,
    serialize_general_entries,
    serialize_operation_lock,
)
from .services import (
    ActiveOperatorsBlockingOfflineError,
    ConflictError,
    ConnectionBlockedError,
    amend_business_unit,
    amend_business_unit_group,
    apply_currency_values_1_to_3,
    apply_general_entries_changes,
    copy_business_unit,
    create_business_unit,
    create_business_unit_group,
    disconnect_operator_session,
    get_active_operator_counts,
    get_or_create_bu_config,
    get_or_create_domain_for_organization,
    heartbeat_operator_session,
    record_bua_audit,
    sweep_stale_sessions,
    transition_connection_status,
    update_business_unit_setup,
)
from .services_currency import (
    balance_journal_lines,
    calculate_transaction_line_values,
    validate_currency_readiness,
)
from .services_access import (
    acquire_operation_lock,
    add_dag_member,
    authorize_operational_module_access,
    configure_and_verify_ssc,
    create_data_access_group,
    evaluate_user_bu_access,
    grant_bu_user_access,
    release_operation_lock,
    remove_dag_member,
    revoke_bu_user_access,
    sweep_expired_operation_locks,
    update_data_access_group,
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
                | Q(description__icontains=search)
                | Q(bun_config__lookup_code__icontains=search)
                | Q(bun_config__short_heading__icontains=search)
                | Q(group__name__icontains=search)
                | Q(group__code__icontains=search)
                | Q(last_action_code__icontains=search)
                | Q(last_action_comment__icontains=search)
            ).distinct()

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

        authorized_domains = list(scope_domains_for_user(request.user).order_by("name"))
        all_domain_ids = list({d.id for d in authorized_domains} | {domain.id})

        domain_counts, group_counts, bu_counts = get_active_operator_counts(
            domain_ids=all_domain_ids,
            group_ids=paged_group_ids,
            bu_ids=paged_bu_ids,
        )

        domain_group_totals = {
            row["domain_id"]: row["cnt"]
            for row in BusinessUnitGroup.objects.filter(domain_id__in=all_domain_ids)
            .values("domain_id")
            .annotate(cnt=Count("id"))
        }
        domain_bu_totals = {
            row["domain_id"]: row["cnt"]
            for row in BusinessUnit.objects.filter(domain_id__in=all_domain_ids)
            .values("domain_id")
            .annotate(cnt=Count("id"))
        }

        capabilities = user_capability_map(request.user)
        serializer_ctx = {
            "domain_counts": domain_counts,
            "group_counts": group_counts,
            "bu_counts": bu_counts,
            "group_bu_totals": group_bu_totals,
            "units_by_group": units_by_group,
            "capabilities": capabilities,
        }

        domains_payload = []
        for dom in authorized_domains:
            d_data = DomainNodeSerializer(dom, context=serializer_ctx).data
            d_data["group_count"] = domain_group_totals.get(dom.id, 0)
            d_data["business_unit_count"] = domain_bu_totals.get(dom.id, 0)
            domains_payload.append(d_data)

        # Summary metrics across all visible entities in this Domain (avoid duplicate query when unfiltered)
        any_unit_filter = bool(search or group_type_filter in GroupType.values or status_filter or sync_filter in ("true", "1", "false", "0"))
        summary_units = list(all_units_qs) if any_unit_filter else filtered_units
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
                "domains": domains_payload,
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
        bu_status = None
        disconnection_warning = False
        disconnection_message = ""
        if bu is not None:
            bu.refresh_from_db()
            bu_status = bu.connection_status
            if bu.connection_status == "GOING_OFFLINE":
                disconnection_warning = True
                disconnection_message = (
                    f"Business Unit '{bu.code}' is Going Offline. Complete or save active work before disconnection finishes."
                )

        return Response(
            {
                "session_id": str(session.id),
                "session_scope": session.session_scope,
                "business_unit_status": bu_status,
                "disconnection_warning": disconnection_warning,
                "disconnection_message": disconnection_message,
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
    """Read-only tenant-scoped BUA History & Audit Trail with rich search, filtering, and pagination."""

    permission_classes = [IsAuthenticated, CanViewBUAAudit]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        if domain is None:
            return Response({"count": 0, "page": 1, "page_size": 50, "total_pages": 1, "results": []})

        qs = BUAAuditLog.objects.filter(domain=domain)

        entity_id = (request.query_params.get("entity_id") or "").strip()
        if entity_id:
            qs = qs.filter(entity_id=entity_id)

        entity_type = (request.query_params.get("entity_type") or "").strip().upper()
        if entity_type:
            qs = qs.filter(entity_type=entity_type)

        entity_code = (request.query_params.get("entity_code") or "").strip().upper()
        if entity_code:
            qs = qs.filter(entity_code__iexact=entity_code)

        bu_code = (request.query_params.get("bu_code") or "").strip().upper()
        if bu_code:
            qs = qs.filter(Q(entity_code__iexact=bu_code) | Q(target_bu_code__iexact=bu_code))

        group_code = (request.query_params.get("group_code") or "").strip().upper()
        if group_code:
            qs = qs.filter(
                Q(group_code_snapshot__iexact=group_code)
                | Q(target_group_code__iexact=group_code)
                | Q(entity_type="GROUP", entity_code__iexact=group_code)
            )

        target_bu_code = (request.query_params.get("target_bu_code") or "").strip().upper()
        if target_bu_code:
            qs = qs.filter(target_bu_code__iexact=target_bu_code)

        target_environment = (request.query_params.get("target_environment") or "").strip()
        if target_environment:
            qs = qs.filter(target_environment__icontains=target_environment)

        source_environment = (request.query_params.get("source_environment") or "").strip()
        if source_environment:
            qs = qs.filter(source_environment__icontains=source_environment)

        action_code = (request.query_params.get("action_code") or "").strip().upper()
        if action_code:
            qs = qs.filter(action_code__icontains=action_code)

        result = (request.query_params.get("result") or "").strip().upper()
        if result:
            qs = qs.filter(result=result)

        date_from = (request.query_params.get("date_from") or "").strip()
        if date_from:
            qs = qs.filter(occurred_at__date__gte=date_from)

        date_to = (request.query_params.get("date_to") or "").strip()
        if date_to:
            qs = qs.filter(occurred_at__date__lte=date_to)

        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(entity_code__icontains=search)
                | Q(action_code__icontains=search)
                | Q(action_description__icontains=search)
                | Q(operator_email__icontains=search)
                | Q(comment__icontains=search)
                | Q(group_code_snapshot__icontains=search)
                | Q(target_group_code__icontains=search)
                | Q(target_bu_code__icontains=search)
                | Q(target_environment__icontains=search)
            )

        try:
            page = max(1, int(request.query_params.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = min(200, max(1, int(request.query_params.get("page_size", 50))))
        except (TypeError, ValueError):
            page_size = 50

        total = qs.count()
        offset = (page - 1) * page_size
        entries = list(qs[offset : offset + page_size])
        return Response(
            {
                "count": total,
                "page": page,
                "page_size": page_size,
                "total_pages": max(1, (total + page_size - 1) // page_size),
                "results": BUAAuditLogSerializer(entries, many=True).data,
            }
        )


# ── Phase 2 Views: Group & Business Unit Create, Amend, Copy ─────────────────


def _validation_error_payload(exc: ValidationError) -> dict:
    if hasattr(exc, "message_dict"):
        first_msg = next(iter(exc.message_dict.values()))
        detail = first_msg[0] if isinstance(first_msg, list) and first_msg else str(exc)
        return {"detail": detail, "errors": exc.message_dict}
    return {"detail": exc.messages[0] if getattr(exc, "messages", None) else str(exc)}


class BusinessUnitGroupListCreateView(APIView):
    """List groups in Domain or create a new Live / Store / Packed Store group."""

    def get_permissions(self):
        if self.request.method == "GET":
            return [IsAuthenticated(), CanViewBUADashboard()]
        return [IsAuthenticated(), CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})

        groups = list(scope_groups_for_user(request.user, domain=domain).order_by("name", "code"))
        group_bu_totals = {
            row["group_id"]: row["cnt"]
            for row in BusinessUnit.objects.filter(domain=domain)
            .values("group_id")
            .annotate(cnt=Count("id"))
        }
        ctx = {
            "group_bu_totals": group_bu_totals,
            "units_by_group": {},
            "capabilities": user_capability_map(request.user),
        }
        return Response({"results": BusinessUnitGroupNodeSerializer(groups, many=True, context=ctx).data})

    def post(self, request):
        serializer = BusinessUnitGroupCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            domain = _resolve_target_domain(request, explicit_org_id=data.get("organization_id"))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Organization Domain not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            group = create_business_unit_group(
                domain=domain,
                code=data["code"],
                name=data["name"],
                group_type=data["group_type"],
                actor=request.user,
                language_code=data.get("language_code", "en-GB"),
                language_description=data.get("language_description", "English"),
                ssc_active=data.get("ssc_active", False),
                connection_status=data.get("connection_status"),
                comment=data.get("comment", ""),
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        ctx = {"group_bu_totals": {group.id: 0}, "units_by_group": {}, "capabilities": user_capability_map(request.user)}
        return Response(BusinessUnitGroupNodeSerializer(group, context=ctx).data, status=status.HTTP_201_CREATED)


class BusinessUnitGroupDetailView(APIView):
    """Retrieve or amend an existing Business Unit Group."""

    def get_permissions(self):
        if self.request.method == "GET":
            return [IsAuthenticated(), CanViewBUADashboard()]
        return [IsAuthenticated(), CanAdministerBUA()]

    def get(self, request, group_id):
        group = scope_groups_for_user(request.user).filter(id=group_id).first()
        if group is None:
            return Response({"detail": "Business unit group not found."}, status=status.HTTP_404_NOT_FOUND)
        count = BusinessUnit.objects.filter(group=group).count()
        ctx = {"group_bu_totals": {group.id: count}, "units_by_group": {}, "capabilities": user_capability_map(request.user)}
        return Response(BusinessUnitGroupNodeSerializer(group, context=ctx).data)

    def patch(self, request, group_id):
        group = scope_groups_for_user(request.user).filter(id=group_id).first()
        if group is None:
            return Response({"detail": "Business unit group not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = BusinessUnitGroupAmendSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        comment = data.pop("comment", "")

        try:
            updated = amend_business_unit_group(
                group=group,
                actor=request.user,
                data=data,
                comment=comment,
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        count = BusinessUnit.objects.filter(group=updated).count()
        ctx = {"group_bu_totals": {updated.id: count}, "units_by_group": {}, "capabilities": user_capability_map(request.user)}
        return Response(BusinessUnitGroupNodeSerializer(updated, context=ctx).data)


class BusinessUnitListCreateView(APIView):
    """List accessible business units or create a new Business Unit into Setup."""

    def get_permissions(self):
        if self.request.method == "GET":
            return [IsAuthenticated(), CanViewBUADashboard()]
        return [IsAuthenticated(), CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})

        units = list(scope_business_units_for_user(request.user, domain=domain).order_by("code", "name"))
        ctx = {"capabilities": user_capability_map(request.user)}
        return Response({"results": BusinessUnitNodeSerializer(units, many=True, context=ctx).data})

    def post(self, request):
        serializer = BusinessUnitCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        group = scope_groups_for_user(request.user).filter(id=data["group_id"]).first()
        if group is None:
            # Distinguish non-existent from cross-tenant unauthorized when possible
            if BusinessUnitGroup.objects.filter(id=data["group_id"]).exists():
                return Response(
                    {"detail": "Cannot create business units outside your organization."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return Response({"detail": "Business unit group not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            bu = create_business_unit(
                group=group,
                code=data["code"],
                name=data.get("name", ""),
                description=data.get("description", ""),
                actor=request.user,
                language_code=data.get("language_code", "en-GB"),
                language_description=data.get("language_description", "English"),
                ssc_active=data.get("ssc_active", False),
                comment=data.get("comment", ""),
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        ctx = {"capabilities": user_capability_map(request.user)}
        return Response(BusinessUnitDetailSerializer(bu, context=ctx).data, status=status.HTTP_201_CREATED)


class BusinessUnitDetailView(APIView):
    """Retrieve or amend a Business Unit (and enforce delete safeguard)."""

    def get_permissions(self):
        if self.request.method == "GET":
            return [IsAuthenticated(), CanViewBUADashboard()]
        return [IsAuthenticated(), CanAdministerBUA()]

    def get(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            if BusinessUnit.objects.filter(id=bu_id).exists():
                return Response({"detail": "Not authorized to access this business unit."}, status=status.HTTP_403_FORBIDDEN)
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        _, _, bu_counts = get_active_operator_counts(domain_ids=[], group_ids=[], bu_ids=[bu.id])
        ctx = {"bu_counts": bu_counts, "capabilities": user_capability_map(request.user)}
        return Response(BusinessUnitDetailSerializer(bu, context=ctx).data)

    def patch(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            if BusinessUnit.objects.filter(id=bu_id).exists():
                return Response({"detail": "Not authorized to amend this business unit."}, status=status.HTTP_403_FORBIDDEN)
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = BusinessUnitAmendSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        comment = data.pop("comment", "")

        try:
            updated = amend_business_unit(
                bu=bu,
                actor=request.user,
                data=data,
                comment=comment,
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        ctx = {"capabilities": user_capability_map(request.user)}
        return Response(BusinessUnitDetailSerializer(updated, context=ctx).data)


class BusinessUnitCopyView(APIView):
    """Controlled Business Unit copy across Live, Store, and Packed Store groups."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request):
        serializer = BusinessUnitCopySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        source_bu = scope_business_units_for_user(request.user).filter(
            id=data["source_business_unit_id"]
        ).first()
        if source_bu is None:
            if BusinessUnit.objects.filter(id=data["source_business_unit_id"]).exists():
                return Response(
                    {"detail": "Not authorized to copy this source business unit."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return Response({"detail": "Source business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        dest_group = scope_groups_for_user(request.user).filter(
            id=data["destination_group_id"]
        ).first()
        if dest_group is None:
            if BusinessUnitGroup.objects.filter(id=data["destination_group_id"]).exists():
                return Response(
                    {"detail": "Not authorized for destination business unit group."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return Response({"detail": "Destination business unit group not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            copied = copy_business_unit(
                source_bu=source_bu,
                destination_group=dest_group,
                new_code=data["new_code"],
                new_name=data.get("new_name", ""),
                new_description=data.get("new_description", ""),
                copy_configuration=data.get("copy_configuration", True),
                copy_transaction_data=data.get("copy_transaction_data", False),
                actor=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        ctx = {"capabilities": user_capability_map(request.user)}
        return Response(BusinessUnitDetailSerializer(copied, context=ctx).data, status=status.HTTP_201_CREATED)


# ── Phase 3 Views: Business Unit Setup (Header + General Entries) & Calendars ─


def _setup_response_payload(bu: BusinessUnit, user) -> dict:
    cfg = get_or_create_bu_config(bu)
    _, _, bu_counts = get_active_operator_counts(domain_ids=[], group_ids=[], bu_ids=[bu.id])
    ctx = {"bu_counts": bu_counts, "capabilities": user_capability_map(user)}

    calendars = FinancialCalendar.objects.filter(domain=bu.domain, is_active=True).order_by("-fiscal_year", "code")
    dags = DataAccessGroup.objects.filter(domain=bu.domain, is_active=True).order_by("code")
    currencies = CurrencyCode.objects.filter(domain=bu.domain, is_active=True).order_by("code")
    accounts = (
        AccountReference.objects.filter(domain=bu.domain, is_active=True)
        .filter(Q(business_unit=bu) | Q(business_unit__isnull=True))
        .order_by("account_code")
    )
    archive_candidates = (
        BusinessUnit.objects.filter(domain=bu.domain)
        .exclude(pk=bu.pk)
        .select_related("group")
        .order_by("code")
    )
    addresses = AddressRecord.objects.filter(domain=bu.domain, is_active=True).order_by("address_code")
    pay_terms = PaymentTermsGroup.objects.filter(domain=bu.domain, is_active=True).order_by("code")
    pay_methods = PaymentMethod.objects.filter(domain=bu.domain, is_active=True).order_by("code")
    currency_values = serialize_currency_values_1_to_3(cfg)
    from ledger.readiness import compute_bu_setup_readiness
    from ledger.services import get_bu_ledger_assignments

    return {
        "header": BusinessUnitDetailSerializer(bu, context=ctx).data,
        "name_and_addresses": serialize_bu_name_and_addresses(bu),
        "general_entries": serialize_general_entries(bu, cfg, user),
        **currency_values,
        "data_access": serialize_bu_data_access_context(bu),
        "currency_readiness_issues": validate_currency_readiness(bu, cfg),
        "ledger_assignments": get_bu_ledger_assignments(bu=bu, user=user),
        "readiness": compute_bu_setup_readiness(bu=bu, user=user),
        "reference_options": {
            "financial_calendars": FinancialCalendarSerializer(calendars, many=True).data,
            "currency_codes": CurrencyCodeSerializer(currencies, many=True).data,
            "accounts": AccountReferenceSerializer(accounts, many=True).data,
            "data_access_groups": [
                {"id": str(d.id), "code": d.code, "name": d.name} for d in dags
            ],
            "addresses": AddressRecordSerializer(addresses, many=True).data,
            "payment_terms_groups": PaymentTermsGroupSerializer(pay_terms, many=True).data,
            "payment_methods": PaymentMethodSerializer(pay_methods, many=True).data,
            "address_designations": [{"value": k, "label": v} for k, v in AddressDesignation.choices],
            "archive_candidates": [
                {
                    "id": str(c.id),
                    "code": c.code,
                    "name": c.name,
                    "group_name": c.group.name,
                    "group_type": c.group.group_type,
                }
                for c in archive_candidates
            ],
        },
    }


class BusinessUnitSetupView(APIView):
    """Retrieve or update full Business Unit Setup (Header + General Entries)."""

    def get_permissions(self):
        if self.request.method == "GET":
            return [IsAuthenticated(), CanViewBUADashboard()]
        return [IsAuthenticated(), CanAdministerBUA()]

    def get(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            if BusinessUnit.objects.filter(id=bu_id).exists():
                return Response({"detail": "Not authorized to access this business unit."}, status=status.HTTP_403_FORBIDDEN)
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(_setup_response_payload(bu, request.user))

    def patch(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            if BusinessUnit.objects.filter(id=bu_id).exists():
                return Response({"detail": "Not authorized to configure this business unit."}, status=status.HTTP_403_FORBIDDEN)
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = BusinessUnitSetupPayloadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            updated_bu, _, warnings = update_business_unit_setup(
                bu=bu,
                actor=request.user,
                header_data=data.get("header"),
                general_data=data.get("general_entries"),
                value1_data=data.get("value1"),
                value2_data=data.get("value2"),
                value3_data=data.get("value3"),
                value4_data=data.get("value4"),
                value5_data=data.get("value5"),
                memo_data=data.get("memo"),
                comment=data.get("comment", ""),
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        payload = _setup_response_payload(updated_bu, request.user)
        payload["warnings"] = warnings
        return Response(payload)

    def put(self, request, bu_id):
        return self.patch(request, bu_id)


class BusinessUnitSetupValidateView(APIView):
    """Dry-run validation of Business Unit Setup without persisting."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = BusinessUnitSetupPayloadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({"valid": False, "errors": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        cfg = get_or_create_bu_config(bu)
        try:
            warnings = apply_general_entries_changes(
                bu=bu,
                config=cfg,
                general_data=dict(serializer.validated_data.get("general_entries") or {}),
                run_clean=False,
            )
            apply_currency_values_1_to_3(
                bu=bu,
                config=cfg,
                value1_data=serializer.validated_data.get("value1"),
                value2_data=serializer.validated_data.get("value2"),
                value3_data=serializer.validated_data.get("value3"),
                value4_data=serializer.validated_data.get("value4"),
                value5_data=serializer.validated_data.get("value5"),
                memo_data=serializer.validated_data.get("memo"),
            )
            cfg.full_clean()
        except ConflictError as exc:
            return Response({"valid": False, "detail": exc.message}, status=exc.status_code)
        except ValidationError as exc:
            return Response({"valid": False, **_validation_error_payload(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "valid": True,
                "warnings": warnings,
                "effective_max_periods": cfg.effective_max_periods,
                "currency_readiness_issues": validate_currency_readiness(bu, cfg),
            }
        )


class FinancialCalendarListCreateView(APIView):
    """List or create Domain-scoped Financial Calendars."""

    def get_permissions(self):
        if self.request.method == "GET":
            return [IsAuthenticated(), CanViewBUADashboard()]
        return [IsAuthenticated(), CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})
        cals = FinancialCalendar.objects.filter(domain=domain).order_by("-fiscal_year", "code")
        return Response({"results": FinancialCalendarSerializer(cals, many=True).data})

    def post(self, request):
        serializer = FinancialCalendarCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            domain = _resolve_target_domain(request, explicit_org_id=data.get("organization_id"))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Domain not found."}, status=status.HTTP_404_NOT_FOUND)

        code = data["code"].strip().upper()
        if FinancialCalendar.objects.filter(domain=domain, code=code).exists():
            return Response(
                {"detail": f"Financial calendar '{code}' already exists in this Domain."},
                status=status.HTTP_409_CONFLICT,
            )

        cal = FinancialCalendar.objects.create(
            domain=domain,
            code=code,
            name=data["name"].strip(),
            fiscal_year=data["fiscal_year"],
            fiscal_year_start_date=data.get("fiscal_year_start_date"),
            period_count=data["period_count"],
            current_open_period=data.get("current_open_period", 1),
            is_active=data.get("is_active", True),
        )
        return Response(FinancialCalendarSerializer(cal).data, status=status.HTTP_201_CREATED)


# ── Phase 4 Views: Reference Currencies, Rates, Accounts & Calculation Previews ──


class CurrencyCodeListCreateView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})
        qs = CurrencyCode.objects.filter(domain=domain).order_by("code")
        return Response({"results": CurrencyCodeSerializer(qs, many=True).data})

    def post(self, request):
        serializer = CurrencyCodeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request, explicit_org_id=data.get("organization_id"))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Domain not found."}, status=status.HTTP_404_NOT_FOUND)

        code = data["code"].strip().upper()
        if CurrencyCode.objects.filter(domain=domain, code=code).exists():
            return Response({"detail": f"Currency '{code}' already exists in this Domain."}, status=status.HTTP_409_CONFLICT)
        try:
            obj = CurrencyCode.objects.create(
                domain=domain,
                code=code,
                name=data["name"].strip(),
                decimal_places=data["decimal_places"],
                is_active=data["is_active"],
            )
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(CurrencyCodeSerializer(obj).data, status=status.HTTP_201_CREATED)


class CurrencyPeriodRateListCreateView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})
        qs = CurrencyPeriodRate.objects.filter(domain=domain)
        return Response({"results": CurrencyPeriodRateSerializer(qs, many=True).data})

    def post(self, request):
        serializer = CurrencyPeriodRateCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request, explicit_org_id=data.get("organization_id"))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Domain not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            obj, _ = CurrencyPeriodRate.objects.update_or_create(
                domain=domain,
                from_currency=data["from_currency"].strip().upper(),
                to_currency=data["to_currency"].strip().upper(),
                fiscal_year=data["fiscal_year"],
                period_number=data["period_number"],
                defaults={"rate": data["rate"], "is_active": data["is_active"]},
            )
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(CurrencyPeriodRateSerializer(obj).data, status=status.HTTP_201_CREATED)


class CurrencyDailyRateListCreateView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})
        qs = CurrencyDailyRate.objects.filter(domain=domain)
        return Response({"results": CurrencyDailyRateSerializer(qs, many=True).data})

    def post(self, request):
        serializer = CurrencyDailyRateCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request, explicit_org_id=data.get("organization_id"))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Domain not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            obj, _ = CurrencyDailyRate.objects.update_or_create(
                domain=domain,
                from_currency=data["from_currency"].strip().upper(),
                to_currency=data["to_currency"].strip().upper(),
                effective_date=data["effective_date"],
                defaults={"rate": data["rate"], "is_active": data["is_active"]},
            )
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(CurrencyDailyRateSerializer(obj).data, status=status.HTTP_201_CREATED)


class AccountReferenceListCreateView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})
        qs = AccountReference.objects.filter(domain=domain).order_by("account_code")
        bu_id = request.query_params.get("business_unit_id")
        if bu_id:
            qs = qs.filter(Q(business_unit_id=bu_id) | Q(business_unit__isnull=True))
        return Response({"results": AccountReferenceSerializer(qs, many=True).data})

    def post(self, request):
        serializer = AccountReferenceCreateSerializer(data=request.data)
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
            bu = BusinessUnit.objects.filter(id=data["business_unit_id"], domain=domain).first()
            if bu is None:
                return Response({"detail": "Business unit not found in this Domain."}, status=status.HTTP_400_BAD_REQUEST)

        acct_code = data["account_code"].strip().upper()
        if AccountReference.objects.filter(domain=domain, business_unit=bu, account_code=acct_code).exists():
            return Response({"detail": f"Account '{acct_code}' already exists."}, status=status.HTTP_409_CONFLICT)
        try:
            obj = AccountReference.objects.create(
                domain=domain,
                business_unit=bu,
                account_code=acct_code,
                name=data["name"].strip(),
                account_type=data["account_type"],
                is_memo=data["is_memo"],
                is_active=data["is_active"],
            )
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(AccountReferenceSerializer(obj).data, status=status.HTTP_201_CREATED)


class CurrencyCalculatePreviewView(APIView):
    """Calculate transaction currency values (V1/V2/V3) using Decimal engine & Domain rates."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def post(self, request):
        bu_id = request.data.get("business_unit_id")
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first() if bu_id else None
        if bu is None:
            return Response({"detail": "Business unit not found or not authorized."}, status=status.HTTP_404_NOT_FOUND)
        cfg = get_or_create_bu_config(bu)

        tx_date = None
        if request.data.get("tx_date"):
            from datetime import date as date_cls
            try:
                tx_date = date_cls.fromisoformat(str(request.data["tx_date"]))
            except ValueError:
                return Response({"detail": "Invalid tx_date; expected YYYY-MM-DD."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            result = calculate_transaction_line_values(
                bu=bu,
                config=cfg,
                v1_amount=request.data.get("v1_amount"),
                v2_amount=request.data.get("v2_amount"),
                v2_currency_code=request.data.get("v2_currency_code"),
                v3_amount=request.data.get("v3_amount"),
                v4_amount=request.data.get("v4_amount"),
                v4_currency_code=request.data.get("v4_currency_code"),
                v5_amount=request.data.get("v5_amount"),
                memo_amount=request.data.get("memo_amount"),
                account_code=request.data.get("account_code"),
                debit_credit=request.data.get("debit_credit"),
                tx_date=tx_date,
                fiscal_year=request.data.get("fiscal_year"),
                period_number=request.data.get("period_number"),
            )
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "v1_currency_code": result["v1_currency_code"],
                "v1_amount": str(result["v1_amount"]) if result["v1_amount"] is not None else None,
                "v2_currency_code": result["v2_currency_code"],
                "v2_amount": str(result["v2_amount"]) if result["v2_amount"] is not None else None,
                "v3_currency_code": result["v3_currency_code"],
                "v3_amount": str(result["v3_amount"]) if result["v3_amount"] is not None else None,
                "v4_currency_code": result["v4_currency_code"],
                "v4_amount": str(result["v4_amount"]) if result["v4_amount"] is not None else None,
                "v5_currency_code": result["v5_currency_code"],
                "v5_reference_rate": (
                    str(result["v5_reference_rate"]) if result["v5_reference_rate"] is not None else None
                ),
                "v5_amount": None,
                "memo_amount": str(result["memo_amount"]) if result["memo_amount"] is not None else None,
                "memo_unit_label": result["memo_unit_label"],
            }
        )


class JournalBalancePreviewView(APIView):
    """Evaluate journal lines and perform Automatic rounding-balancing preview when eligible."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def post(self, request):
        bu_id = request.data.get("business_unit_id")
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first() if bu_id else None
        if bu is None:
            return Response({"detail": "Business unit not found or not authorized."}, status=status.HTTP_404_NOT_FOUND)
        cfg = get_or_create_bu_config(bu)
        lines = request.data.get("lines")
        if not isinstance(lines, list):
            return Response({"detail": "'lines' must be a list of journal lines."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            result = balance_journal_lines(bu=bu, config=cfg, lines=lines)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(result)


# ── Phase 6 Views: Data Access Groups, User Access, Operation Locks & SSC ────


class DataAccessGroupListCreateView(APIView):
    """List or create Domain-scoped Data Access Groups."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"results": []})
        dags = DataAccessGroup.objects.filter(domain=domain).prefetch_related("memberships__user", "business_units")
        return Response({"results": [serialize_data_access_group(d) for d in dags]})

    def post(self, request):
        serializer = DataAccessGroupCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request, explicit_org_id=data.get("organization_id"))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Domain not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            dag = create_data_access_group(
                domain=domain,
                code=data["code"],
                name=data["name"],
                description=data.get("description", ""),
                is_active=data.get("is_active", True),
                actor=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(serialize_data_access_group(dag), status=status.HTTP_201_CREATED)


class DataAccessGroupDetailView(APIView):
    """Amend a Domain-scoped Data Access Group."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def patch(self, request, dag_id):
        dag = DataAccessGroup.objects.select_related("domain", "domain__organization").filter(id=dag_id).first()
        if dag is None:
            return Response({"detail": "Data Access Group not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = DataAccessGroupUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            updated = update_data_access_group(
                dag=dag,
                name=data.get("name"),
                description=data.get("description"),
                is_active=data.get("is_active"),
                actor=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(serialize_data_access_group(updated))


class DataAccessGroupMemberView(APIView):
    """Add or remove organization users from a Data Access Group."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, dag_id):
        from django.contrib.auth import get_user_model

        dag = DataAccessGroup.objects.select_related("domain", "domain__organization").filter(id=dag_id).first()
        if dag is None:
            return Response({"detail": "Data Access Group not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = DataAccessGroupMemberInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        UserModel = get_user_model()
        target_user = (
            UserModel.objects.filter(id=data["user_id"]).first()
            if data.get("user_id")
            else UserModel.objects.filter(email__iexact=data["email"]).first()
        )
        if target_user is None:
            return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            add_dag_member(
                dag=dag,
                user=target_user,
                granted_by=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(serialize_data_access_group(dag), status=status.HTTP_201_CREATED)

    def delete(self, request, dag_id, user_id):
        from django.contrib.auth import get_user_model

        dag = DataAccessGroup.objects.select_related("domain", "domain__organization").filter(id=dag_id).first()
        if dag is None:
            return Response({"detail": "Data Access Group not found."}, status=status.HTTP_404_NOT_FOUND)
        UserModel = get_user_model()
        target_user = UserModel.objects.filter(id=user_id).first()
        if target_user is None:
            return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            remove_dag_member(dag=dag, user=target_user, actor=request.user, request=request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response(serialize_data_access_group(dag))


class BusinessUnitAccessView(APIView):
    """Manage a Business Unit's assigned Data Access Group and direct user grants."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            return Response({"detail": "Business unit not found or not authorized."}, status=status.HTTP_404_NOT_FOUND)
        return Response(serialize_bu_data_access_context(bu))

    def post(self, request, bu_id):
        from django.contrib.auth import get_user_model

        bu = BusinessUnit.objects.select_related("domain", "domain__organization").filter(id=bu_id).first()
        if bu is None:
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = BusinessUnitAccessGrantInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            if "data_access_group_id" in data:
                update_business_unit_setup(
                    bu=bu,
                    actor=request.user,
                    general_data={"data_access_group_id": data["data_access_group_id"]},
                    comment=data.get("comment", "") or "Updated Business Unit Data Access Group",
                    request=request,
                )
                bu.refresh_from_db()

            if data.get("user_id") or data.get("email"):
                UserModel = get_user_model()
                target_user = (
                    UserModel.objects.filter(id=data["user_id"]).first()
                    if data.get("user_id")
                    else UserModel.objects.filter(email__iexact=data["email"]).first()
                )
                if target_user is None:
                    return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)
                grant_bu_user_access(
                    bu=bu,
                    user=target_user,
                    read_only=data.get("read_only", False),
                    granted_by=request.user,
                    comment=data.get("comment", ""),
                    request=request,
                )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(serialize_bu_data_access_context(bu))

    def delete(self, request, bu_id, user_id):
        from django.contrib.auth import get_user_model

        bu = BusinessUnit.objects.select_related("domain", "domain__organization").filter(id=bu_id).first()
        if bu is None:
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)
        UserModel = get_user_model()
        target_user = UserModel.objects.filter(id=user_id).first()
        if target_user is None:
            return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            revoke_bu_user_access(bu=bu, user=target_user, actor=request.user, request=request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response(serialize_bu_data_access_context(bu))


class BusinessUnitModuleAccessCheckView(APIView):
    """
    Runtime ERP module authorization check endpoint for GL / AP / AR / Reporting.
    Evaluates tenant, Store isolation, connection status, setup readiness, operation locks,
    Data Access Group membership, and read-only enforcement.
    """

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def post(self, request, bu_id):
        bu = BusinessUnit.objects.select_related("domain", "domain__organization", "group", "data_access_group").filter(id=bu_id).first()
        if bu is None:
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        target_user = request.user
        target_user_id = request.data.get("user_id")
        if target_user_id and str(target_user_id) != str(request.user.id):
            if not is_bua_admin(request.user):
                return Response({"detail": "Only BUA administrators can check access for another user."}, status=status.HTTP_403_FORBIDDEN)
            from django.contrib.auth import get_user_model
            UserModel = get_user_model()
            target_user = UserModel.objects.filter(id=target_user_id).first()
            if target_user is None:
                return Response({"detail": "Target user not found."}, status=status.HTTP_404_NOT_FOUND)

        write_req = bool(request.data.get("write", False))
        enforce = bool(request.data.get("enforce", False))
        module_name = str(request.data.get("module_name") or "ERP")[:40]

        if enforce:
            try:
                decision = authorize_operational_module_access(
                    target_user, bu, write=write_req, module_name=module_name, request=request
                )
            except ConflictError as exc:
                return Response({"allowed": False, "detail": exc.message}, status=exc.status_code)
            except PermissionDenied as exc:
                return Response({"allowed": False, "detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
            return Response(decision)

        return Response(evaluate_user_bu_access(target_user, bu, write=write_req))


class BusinessUnitLockListAcquireView(APIView):
    """List or acquire an exclusive administrative operation lock on a Business Unit."""

    def get_permissions(self):
        return [IsAuthenticated(), CanViewBUADashboard() if self.request.method == "GET" else CanAdministerBUA()]

    def get(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            return Response({"detail": "Business unit not found or not authorized."}, status=status.HTTP_404_NOT_FOUND)
        sweep_expired_operation_locks(domain=bu.domain)
        locks = BusinessUnitOperationLock.objects.filter(business_unit=bu, is_active=True).select_related("locked_by")
        return Response({"results": [serialize_operation_lock(lk) for lk in locks]})

    def post(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            return Response({"detail": "Business unit not found or not authorized."}, status=status.HTTP_404_NOT_FOUND)
        serializer = OperationLockAcquireSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            lock = acquire_operation_lock(
                bu=bu,
                operation_type=data["operation_type"],
                actor=request.user,
                ttl_seconds=data["ttl_seconds"],
                session_key=data.get("session_key", ""),
                notes=data.get("notes", ""),
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response(serialize_operation_lock(lock), status=status.HTTP_201_CREATED)


class OperationLockReleaseView(APIView):
    """Release an active exclusive administrative lock."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, lock_id):
        lock = (
            BusinessUnitOperationLock.objects.select_related("domain", "domain__organization", "business_unit", "locked_by")
            .filter(id=lock_id)
            .first()
        )
        if lock is None:
            return Response({"detail": "Operation lock not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            released = release_operation_lock(
                lock=lock,
                actor=request.user,
                comment=str(request.data.get("comment") or ""),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response(serialize_operation_lock(released))


class BusinessUnitSSCControlView(APIView):
    """Configure SSC flag or verify runtime SSC connectivity separately."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            return Response({"detail": "Business unit not found or not authorized."}, status=status.HTTP_404_NOT_FOUND)
        serializer = BUSSCControlSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            updated = configure_and_verify_ssc(
                bu=bu,
                action=data["action"],
                ssc_active=data.get("ssc_active"),
                simulate_reachable=data.get("simulate_reachable", True),
                actor=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        ctx = {"capabilities": user_capability_map(request.user)}
        return Response(BusinessUnitDetailSerializer(updated, context=ctx).data)
