"""
bua/views_archive.py

Phase 6 Extension (Stage 4) API views:
  - Archive configuration context & 10-point prerequisites check
  - Archive / Delete-Only job launch & cancellation
  - Archive History listing (filterable by date, archive ID, BU, group)
  - Archive Failure Reasons viewer (filterable by transaction type, BU, archive ID)
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ArchiveFailureReason, ArchiveJob, BusinessUnit
from .permissions import (
    CanAdministerBUA,
    CanViewBUADashboard,
    is_platform_admin,
    scope_domains_for_user,
)
from .serializers import (
    ArchiveExecuteSerializer,
    serialize_archive_failure_reason,
    serialize_archive_job,
)
from .services import ConflictError
from .services_archive import cancel_archive_job, get_archive_context, start_archive_job


def _validation_error_payload(exc: ValidationError) -> dict:
    if hasattr(exc, "message_dict"):
        return exc.message_dict
    if hasattr(exc, "messages"):
        return {"detail": " ".join(str(m) for m in exc.messages)}
    return {"detail": str(exc)}


def _get_scoped_bu_for_admin(user, bu_id) -> BusinessUnit | None:
    bu = BusinessUnit.objects.select_related("domain", "domain__organization", "group").filter(id=bu_id).first()
    if bu is None:
        return None
    if not is_platform_admin(user) and getattr(user, "organization_id", None) != bu.domain.organization_id:
        raise PermissionDenied("Cross-organization archive access is denied.")
    return bu


class BusinessUnitArchiveContextView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request, bu_id):
        try:
            bu = _get_scoped_bu_for_admin(request.user, bu_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if bu is None:
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(get_archive_context(bu=bu, actor=request.user))


class BusinessUnitArchiveExecuteView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, bu_id):
        try:
            bu = _get_scoped_bu_for_admin(request.user, bu_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if bu is None:
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = ArchiveExecuteSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            job = start_archive_job(
                bu=bu,
                actor=request.user,
                is_delete_only=data.get("is_delete_only", False),
                confirm_delete_only=data.get("confirm_delete_only", False),
                confirm_bu_code=data.get("confirm_bu_code", ""),
                ledger_archive=data.get("ledger_archive", False),
                archive_period=data.get("archive_period"),
                order_fulfilment_archive=data.get("order_fulfilment_archive", False),
                archive_cutoff_date=data.get("archive_cutoff_date"),
                switch_off_detail_auditing=data.get("switch_off_detail_auditing", False),
                generate_failure_reasons=data.get("generate_failure_reasons", True),
                comment=data.get("comment", ""),
                execute_inline=data.get("execute_inline", False),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        refreshed = ArchiveJob.objects.select_related(
            "operation_job", "operation_job__requested_by", "requested_by"
        ).get(id=job.id)
        return Response(serialize_archive_job(refreshed), status=status.HTTP_202_ACCEPTED)


class ArchiveJobCancelView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, job_id):
        job = ArchiveJob.objects.select_related("domain", "operation_job", "requested_by").filter(id=job_id).first()
        if job is None:
            return Response({"detail": "Archive job not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            updated = cancel_archive_job(archive_job=job, actor=request.user)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(serialize_archive_job(updated))


class ArchiveHistoryListView(APIView):
    """Filterable Archive History surviving BU statuses and linking failures."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        org_id = request.query_params.get("organization_id")
        domains = scope_domains_for_user(request.user, organization_id=org_id)
        qs = (
            ArchiveJob.objects.select_related("operation_job", "operation_job__requested_by", "requested_by")
            .prefetch_related("failure_reasons")
            .filter(domain__in=domains)
        )
        bu_code = (request.query_params.get("bu_code") or "").strip().upper()
        archive_code = (request.query_params.get("archive_code") or "").strip().upper()
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        if bu_code:
            qs = qs.filter(Q(live_bu_code=bu_code) | Q(archive_bu_code=bu_code))
        if archive_code:
            qs = qs.filter(archive_code__icontains=archive_code)
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)

        return Response({"results": [serialize_archive_job(j) for j in qs[:100]]})


class ArchiveFailureReasonListView(APIView):
    """Inspect active or historical Archive Failure Reasons by transaction type, BU, or Archive ID."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        org_id = request.query_params.get("organization_id")
        domains = scope_domains_for_user(request.user, organization_id=org_id)
        qs = ArchiveFailureReason.objects.select_related("archive_job").filter(domain__in=domains)

        tx_type = (request.query_params.get("transaction_type") or "").strip()
        bu_code = (request.query_params.get("bu_code") or "").strip().upper()
        archive_code = (request.query_params.get("archive_code") or "").strip().upper()
        active_only = request.query_params.get("active_only")

        if tx_type and tx_type != "ALL":
            qs = qs.filter(transaction_type=tx_type)
        if bu_code:
            qs = qs.filter(business_unit_code=bu_code)
        if archive_code:
            qs = qs.filter(archive_code__icontains=archive_code)
        if active_only == "true":
            qs = qs.filter(is_active_latest=True)

        tx_types = list(
            ArchiveFailureReason.objects.filter(domain__in=domains)
            .values_list("transaction_type", flat=True)
            .distinct()
            .order_by("transaction_type")
        )
        return Response(
            {
                "transaction_types": tx_types,
                "results": [serialize_archive_failure_reason(r) for r in qs[:200]],
            }
        )
