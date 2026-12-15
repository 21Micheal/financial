"""
bua/views_sync.py

Phase 6 Extension (Stage 3) API views:
  - Analyze synchronization (BU or Group vs Domain / Packed Store Snapshot)
  - Inspect SyncJob summaries, object validation status & progress
  - Validate objects & rules
  - List/filter conflicts + diff/children preview
  - Individual & bulk conflict resolution (with preview & validation)
  - Final validation, preview & atomic synchronization execution
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import BusinessUnit, BusinessUnitGroup, SyncJob
from .permissions import CanAdministerBUA, is_platform_admin, scope_domains_for_user
from .serializers import (
    SyncAnalyzeSerializer,
    SyncBulkResolveSerializer,
    SyncExecuteSerializer,
    SyncResolveItemSerializer,
    serialize_sync_conflict,
    serialize_sync_job,
)
from .services import ConflictError
from .services_sync import (
    analyze_synchronization,
    bulk_resolve_sync_conflicts,
    execute_sync_job,
    resolve_sync_conflict_item,
    validate_sync_job,
)


def _validation_error_payload(exc: ValidationError) -> dict:
    if hasattr(exc, "message_dict"):
        return exc.message_dict
    if hasattr(exc, "messages"):
        return {"detail": " ".join(str(m) for m in exc.messages)}
    return {"detail": str(exc)}


def _get_authorized_sync_job(user, job_id) -> SyncJob | None:
    job = (
        SyncJob.objects.select_related(
            "operation_job",
            "operation_job__requested_by",
            "domain",
            "domain__organization",
            "source_group",
            "source_bu",
            "created_by",
        )
        .prefetch_related("object_summaries")
        .filter(id=job_id)
        .first()
    )
    if job is None:
        return None
    if not is_platform_admin(user) and getattr(user, "organization_id", None) != job.domain.organization_id:
        raise PermissionDenied("Cross-organization synchronization access is denied.")
    return job


class SyncJobListView(APIView):
    """List persisted Synchronization Jobs so admins can resume pending or inspect completed jobs."""

    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request):
        org_id = request.query_params.get("organization_id")
        domains = scope_domains_for_user(request.user, organization_id=org_id)
        qs = (
            SyncJob.objects.select_related(
                "operation_job",
                "operation_job__requested_by",
                "domain",
                "source_group",
                "source_bu",
                "created_by",
            )
            .prefetch_related("object_summaries")
            .filter(domain__in=domains)
        )
        entity_type = request.query_params.get("entity_type")
        entity_id = request.query_params.get("entity_id")
        if entity_type == "BUSINESS_UNIT" and entity_id:
            qs = qs.filter(source_bu_id=entity_id)
        elif entity_type == "GROUP" and entity_id:
            qs = qs.filter(source_group_id=entity_id)
        return Response({"jobs": [serialize_sync_job(j) for j in qs[:20]]})


class SyncAnalyzeView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request):
        serializer = SyncAnalyzeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Enforce explicit tenant check before delegating to service
        etype = data["entity_type"]
        eid = str(data["entity_id"])
        if etype == "BUSINESS_UNIT":
            exists = BusinessUnit.objects.select_related("domain").filter(id=eid).first()
            if exists and not is_platform_admin(request.user) and exists.domain.organization_id != request.user.organization_id:
                return Response({"detail": "Cross-organization synchronization access is denied."}, status=status.HTTP_403_FORBIDDEN)
        else:
            exists = BusinessUnitGroup.objects.select_related("domain").filter(id=eid).first()
            if exists and not is_platform_admin(request.user) and exists.domain.organization_id != request.user.organization_id:
                return Response({"detail": "Cross-organization synchronization access is denied."}, status=status.HTTP_403_FORBIDDEN)

        try:
            job = analyze_synchronization(
                entity_type=etype,
                entity_id=eid,
                target_mode=data["target_mode"],
                actor=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        refreshed = _get_authorized_sync_job(request.user, job.id)
        return Response(serialize_sync_job(refreshed), status=status.HTTP_201_CREATED)


class SyncJobDetailView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request, job_id):
        try:
            job = _get_authorized_sync_job(request.user, job_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if job is None:
            return Response({"detail": "Synchronization job not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(serialize_sync_job(job))


class SyncJobValidateView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, job_id):
        try:
            job = _get_authorized_sync_job(request.user, job_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if job is None:
            return Response({"detail": "Synchronization job not found."}, status=status.HTTP_404_NOT_FOUND)
        comment = (request.data or {}).get("comment", "")
        try:
            updated = validate_sync_job(sync_job=job, actor=request.user, comment=comment, request=request)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
        return Response(serialize_sync_job(_get_authorized_sync_job(request.user, updated.id)))


class SyncConflictListView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request, job_id):
        try:
            job = _get_authorized_sync_job(request.user, job_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if job is None:
            return Response({"detail": "Synchronization job not found."}, status=status.HTTP_404_NOT_FOUND)

        qs = job.conflict_items.select_related("resolved_by").all()
        object_type = request.query_params.get("object_type")
        is_mandatory = request.query_params.get("is_mandatory")
        resolution = request.query_params.get("resolution")
        validation_result = request.query_params.get("validation_result")
        search = (request.query_params.get("search") or "").strip()

        if object_type and object_type != "ALL":
            qs = qs.filter(object_type=object_type)
        if is_mandatory in ("true", "false"):
            qs = qs.filter(is_mandatory=(is_mandatory == "true"))
        if resolution and resolution != "ALL":
            qs = qs.filter(resolution=resolution)
        if validation_result and validation_result != "ALL":
            qs = qs.filter(validation_result=validation_result)
        if search:
            qs = qs.filter(
                Q(record_code__icontains=search)
                | Q(business_unit_code__icontains=search)
                | Q(object_label__icontains=search)
            )

        return Response(
            {
                "sync_job_id": str(job.id),
                "count": qs.count(),
                "items": [serialize_sync_conflict(c) for c in qs],
            }
        )


class SyncConflictResolveView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, job_id, item_id):
        try:
            job = _get_authorized_sync_job(request.user, job_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if job is None:
            return Response({"detail": "Synchronization job not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = SyncResolveItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            item, updated_job = resolve_sync_conflict_item(
                sync_job=job,
                item_id=str(item_id),
                resolution=data["resolution"],
                mapped_target_code=data.get("mapped_target_code", ""),
                new_target_code=data.get("new_target_code", ""),
                actor=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "item": serialize_sync_conflict(item),
                "job": serialize_sync_job(_get_authorized_sync_job(request.user, updated_job.id)),
            }
        )


class SyncConflictBulkResolveView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, job_id):
        try:
            job = _get_authorized_sync_job(request.user, job_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if job is None:
            return Response({"detail": "Synchronization job not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = SyncBulkResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            result = bulk_resolve_sync_conflicts(
                sync_job=job,
                item_ids=[str(i) for i in data.get("item_ids") or []],
                filters=data.get("filters") or {},
                resolution=data["resolution"],
                mapped_target_code=data.get("mapped_target_code", ""),
                dry_run=data.get("dry_run", False),
                actor=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        refreshed = _get_authorized_sync_job(request.user, job.id)
        return Response({**result, "job": serialize_sync_job(refreshed)})


class SyncJobExecuteView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, job_id):
        try:
            job = _get_authorized_sync_job(request.user, job_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if job is None:
            return Response({"detail": "Synchronization job not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = SyncExecuteSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            result = execute_sync_job(
                sync_job=job,
                preview_only=data.get("preview_only", False),
                actor=request.user,
                comment=data.get("comment", ""),
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        refreshed = _get_authorized_sync_job(request.user, job.id)
        return Response({**result, "job": serialize_sync_job(refreshed)})
