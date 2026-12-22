"""
bua/views_lifecycle.py

Phase 6 Extension (Stage 2) API Views:
  - Move Business Unit Between Groups (Validate + Execute)
  - Controlled Take Offline (Preflight Inspection + BU/Group Disconnection)
  - Controlled Put Online (Eligibility Inspection + BU/Group Activation)
  - Operator Default Business Unit & All-Groups-Offline Session Context
  - Shared BUAOperationJob Query Endpoints
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AuditEntityType, BUAOperationJob, BusinessUnit, BusinessUnitGroup
from .permissions import (
    CanAdministerBUA,
    CanViewBUADashboard,
    scope_business_units_for_user,
    scope_domains_for_user,
    scope_groups_for_user,
    user_capability_map,
)
from .serializers import (
    BUAOperationJobSerializer,
    BusinessUnitDetailSerializer,
    MoveBusinessUnitSerializer,
    MoveBusinessUnitValidateSerializer,
    OperatorDefaultBUSerializer,
    PutOnlineSerializer,
    TakeOfflineSerializer,
)
from .services import ActiveOperatorsBlockingOfflineError, ConflictError
from .services_lifecycle import (
    evaluate_put_online_eligibility,
    get_operator_session_context,
    move_business_unit,
    preflight_take_offline,
    put_online_entity,
    set_operator_default_business_unit,
    take_offline_entity,
    validate_move_business_unit,
)
from .views import _resolve_target_domain, _validation_error_payload


def _resolve_entity_for_status_action(request, entity_type: str, entity_id):
    norm_type = (entity_type or "").strip().upper()
    if norm_type == AuditEntityType.DOMAIN:
        return None, norm_type, Response(
            {"detail": "The root Domain cannot be taken Offline or changed via lifecycle status actions."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if norm_type == AuditEntityType.GROUP:
        grp = scope_groups_for_user(request.user).filter(id=entity_id).first()
        if grp is None:
            if BusinessUnitGroup.objects.filter(id=entity_id).exists():
                return None, norm_type, Response(
                    {"detail": "Not authorized to administer this Business Unit Group."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return None, norm_type, Response(
                {"detail": "Business Unit Group not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return grp, norm_type, None
    if norm_type == AuditEntityType.BUSINESS_UNIT:
        bu = scope_business_units_for_user(request.user).filter(id=entity_id).first()
        if bu is None:
            if BusinessUnit.objects.filter(id=entity_id).exists():
                return None, norm_type, Response(
                    {"detail": "Not authorized to administer this Business Unit."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return None, norm_type, Response(
                {"detail": "Business Unit not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return bu, norm_type, None
    return None, norm_type, Response({"detail": "Unsupported entity type."}, status=status.HTTP_400_BAD_REQUEST)


class BusinessUnitMoveValidateView(APIView):
    """Run pre-move preconditions, destination checks, and consequence warnings."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            if BusinessUnit.objects.filter(id=bu_id).exists():
                return Response({"detail": "Not authorized to move this Business Unit."}, status=status.HTTP_403_FORBIDDEN)
            return Response({"detail": "Business Unit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = MoveBusinessUnitValidateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dest_id = serializer.validated_data.get("destination_group_id")

        dest_group = None
        if dest_id:
            dest_group = BusinessUnitGroup.objects.select_related("domain").filter(id=dest_id).first()
            if dest_group is None:
                return Response({"detail": "Destination Business Unit Group not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            result = validate_move_business_unit(bu=bu, destination_group=dest_group, actor=request.user)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        return Response(result)


class BusinessUnitMoveView(APIView):
    """Execute validated Business Unit move between groups inside the same Domain."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, bu_id):
        bu = scope_business_units_for_user(request.user).filter(id=bu_id).first()
        if bu is None:
            if BusinessUnit.objects.filter(id=bu_id).exists():
                return Response({"detail": "Not authorized to move this Business Unit."}, status=status.HTTP_403_FORBIDDEN)
            return Response({"detail": "Business Unit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = MoveBusinessUnitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        dest_group = BusinessUnitGroup.objects.select_related("domain").filter(id=data["destination_group_id"]).first()
        if dest_group is None:
            return Response({"detail": "Destination Business Unit Group not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            moved_bu, job = move_business_unit(
                bu=bu,
                destination_group=dest_group,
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
        return Response(
            {
                "business_unit": BusinessUnitDetailSerializer(moved_bu, context=ctx).data,
                "job": BUAOperationJobSerializer(job).data,
            }
        )


class EntityTakeOfflinePreflightView(APIView):
    """Inspect active operators, locks, jobs, and SSC state prior to Take Offline."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request, entity_type, entity_id):
        entity, norm_type, err = _resolve_entity_for_status_action(request, entity_type, entity_id)
        if err is not None:
            return err
        try:
            payload = preflight_take_offline(entity=entity, entity_type=norm_type, actor=request.user)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(payload)

    def post(self, request, entity_type, entity_id):
        return self.get(request, entity_type, entity_id)


class EntityTakeOfflineView(APIView):
    """Controlled Take Offline workflow for Business Unit or Business Unit Group."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, entity_type, entity_id):
        entity, norm_type, err = _resolve_entity_for_status_action(request, entity_type, entity_id)
        if err is not None:
            return err

        serializer = TakeOfflineSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            result = take_offline_entity(
                entity=entity,
                entity_type=norm_type,
                actor=request.user,
                mode=data["mode"],
                force_disconnect=data["force_disconnect"],
                suspend_integrations=data["suspend_integrations"],
                comment=data.get("comment", ""),
                request=request,
            )
        except ActiveOperatorsBlockingOfflineError as exc:
            return Response(
                {"detail": exc.message, "active_operators": exc.active_count, "requires_force_or_drain": True},
                status=status.HTTP_409_CONFLICT,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(result)


class EntityPutOnlineView(APIView):
    """Inspect Put Online eligibility (GET) or execute Put Online (POST) for BU or Live Group."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request, entity_type, entity_id):
        entity, norm_type, err = _resolve_entity_for_status_action(request, entity_type, entity_id)
        if err is not None:
            return err
        if norm_type == AuditEntityType.BUSINESS_UNIT:
            elig = evaluate_put_online_eligibility(entity)
            return Response(
                {
                    "entity_type": norm_type,
                    "entity_id": str(entity.id),
                    "code": entity.code,
                    "name": entity.name,
                    "eligible": elig["eligible"],
                    "reasons": elig["reasons"],
                }
            )
        units = list(entity.business_units.order_by("code"))
        return Response(
            {
                "entity_type": norm_type,
                "entity_id": str(entity.id),
                "code": entity.code,
                "name": entity.name,
                "group_type": entity.group_type,
                "units": [
                    {
                        "id": str(u.id),
                        "code": u.code,
                        "name": u.name,
                        "status": u.connection_status,
                        **evaluate_put_online_eligibility(u),
                    }
                    for u in units
                ],
            }
        )

    def post(self, request, entity_type, entity_id):
        entity, norm_type, err = _resolve_entity_for_status_action(request, entity_type, entity_id)
        if err is not None:
            return err

        serializer = PutOnlineSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        raw_ids = data.get("business_unit_ids")
        bu_ids = [str(uid) for uid in raw_ids] if raw_ids is not None else None

        try:
            result = put_online_entity(
                entity=entity,
                entity_type=norm_type,
                actor=request.user,
                business_unit_ids=bu_ids,
                comment=data.get("comment", ""),
                request=request,
            )
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(result)


class OperatorSessionContextView(APIView):
    """Evaluate or update the operator's Default BU and All-Groups-Offline fallback context."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Organization Domain not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(get_operator_session_context(user=request.user, domain=domain))

    def patch(self, request):
        serializer = OperatorDefaultBUSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request, explicit_org_id=data.get("organization_id"))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"detail": "Organization Domain not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            ctx_payload = set_operator_default_business_unit(
                user=request.user,
                domain=domain,
                business_unit_id=(
                    str(data["default_business_unit_id"]) if data.get("default_business_unit_id") else None
                ),
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(ctx_payload)


class BUAOperationJobListView(APIView):
    """List BUA processing jobs scoped to authorized Domains with filtering and pagination."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if domain is None:
            return Response({"count": 0, "page": 1, "page_size": 50, "total_pages": 1, "results": []})

        qs = BUAOperationJob.objects.filter(domain=domain).select_related("requested_by").order_by("-created_at")
        op_type = (request.query_params.get("operation_type") or "").strip().upper()
        if op_type:
            qs = qs.filter(operation_type=op_type)
        job_status = (request.query_params.get("status") or "").strip().upper()
        if job_status:
            qs = qs.filter(status=job_status)
        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(entity_code_snapshot__icontains=search)
                | Q(entity_name_snapshot__icontains=search)
                | Q(stage__icontains=search)
                | Q(comment__icontains=search)
            )

        try:
            page = max(1, int(request.query_params.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size", 50))))
        except (TypeError, ValueError):
            page_size = 50

        total = qs.count()
        offset = (page - 1) * page_size
        return Response(
            {
                "count": total,
                "page": page,
                "page_size": page_size,
                "total_pages": max(1, (total + page_size - 1) // page_size),
                "results": BUAOperationJobSerializer(qs[offset : offset + page_size], many=True).data,
            }
        )


class BUAOperationJobDetailView(APIView):
    """Inspect a specific BUA processing job status & summary."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request, job_id):
        job = BUAOperationJob.objects.select_related("domain", "requested_by").filter(id=job_id).first()
        if job is None:
            return Response({"detail": "Operation job not found."}, status=status.HTTP_404_NOT_FOUND)
        if not scope_domains_for_user(request.user).filter(id=job.domain_id).exists():
            return Response({"detail": "Not authorized to view this operation job."}, status=status.HTTP_403_FORBIDDEN)
        return Response(BUAOperationJobSerializer(job).data)


class BUAOperationJobRetryView(APIView):
    """Re-run eligible failed/completed idempotent maintenance jobs with full auditing."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, job_id):
        from .models import OperationJobType
        from .services_advanced import (
            enable_trusted_constraints,
            execute_housekeeping,
            recreate_missing_foreign_keys,
            run_referential_integrity_check,
        )

        job = BUAOperationJob.objects.select_related("domain", "group", "business_unit").filter(id=job_id).first()
        if job is None:
            return Response({"detail": "Operation job not found."}, status=status.HTTP_404_NOT_FOUND)
        if not scope_domains_for_user(request.user).filter(id=job.domain_id).exists():
            return Response({"detail": "Cross-organization job retry is denied."}, status=status.HTTP_403_FORBIDDEN)

        comment = f"Retry of job {job.id}"
        try:
            if job.operation_type == OperationJobType.HOUSEKEEPING:
                res = execute_housekeeping(domain=job.domain, comment=comment, actor=request.user, request=request)
                return Response({"retried_from": str(job.id), "result": res})
            if job.operation_type == OperationJobType.ENABLE_CONSTRAINTS:
                res = enable_trusted_constraints(domain=job.domain, comment=comment, actor=request.user, request=request)
                return Response({"retried_from": str(job.id), "result": res})
            if job.operation_type == OperationJobType.INTEGRITY_CHECK:
                scope_type = (job.entity_type_snapshot or "DOMAIN").upper()
                res = run_referential_integrity_check(
                    domain=job.domain,
                    scope_type=scope_type if scope_type in {"DOMAIN", "GROUP", "BUSINESS_UNIT"} else "DOMAIN",
                    group=job.group,
                    business_unit=job.business_unit,
                    comment=comment,
                    actor=request.user,
                    request=request,
                )
                return Response({"retried_from": str(job.id), "result": res})
            if job.operation_type == OperationJobType.RECREATE_FOREIGN_KEYS:
                scope_type = "BUSINESS_UNIT" if job.business_unit_id else "DOMAIN"
                res = recreate_missing_foreign_keys(
                    domain=job.domain,
                    scope_type=scope_type,
                    business_unit=job.business_unit,
                    comment=comment,
                    actor=request.user,
                    request=request,
                )
                return Response({"retried_from": str(job.id), "result": res})
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": exc.message}, status=exc.status_code)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "detail": (
                    f"Job type '{job.operation_type}' requires interactive workflow confirmation and cannot "
                    "be auto-retried blindly. Launch it from its Business Unit Administration action."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
