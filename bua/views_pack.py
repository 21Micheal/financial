"""
bua/views_pack.py

Phase 6 Extension (Stage 5) API views:
  - List Pack Manifests
  - Validate & Execute Business Unit / Single-Group Pack into Store / Packed Store
  - Validate & Execute Store / Packed Store -> Live Group Conversion
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import BusinessUnitGroup, PackManifest
from .permissions import (
    CanAdministerBUA,
    CanViewBUADashboard,
    is_platform_admin,
    scope_domains_for_user,
)
from .serializers import (
    ConvertStoreToLiveSerializer,
    PackRequestSerializer,
    serialize_pack_manifest,
)
from .services import ConflictError
from .services_pack import (
    convert_store_group_to_live,
    start_pack_job,
    validate_convert_store_to_live,
    validate_pack_request,
)


def _validation_error_payload(exc: ValidationError) -> dict:
    if hasattr(exc, "message_dict"):
        return exc.message_dict
    if hasattr(exc, "messages"):
        return {"detail": " ".join(str(m) for m in exc.messages)}
    return {"detail": str(exc)}


class PackManifestListView(APIView):
    """List persisted Pack Manifests for the user's authorized Domain(s)."""

    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request):
        org_id = request.query_params.get("organization_id")
        domains = scope_domains_for_user(request.user, organization_id=org_id)
        qs = PackManifest.objects.select_related(
            "operation_job", "operation_job__requested_by", "requested_by"
        ).filter(domain__in=domains)
        target_group_id = request.query_params.get("target_group_id")
        if target_group_id:
            qs = qs.filter(target_group_id=target_group_id)
        return Response({"results": [serialize_pack_manifest(m) for m in qs[:50]]})


class PackValidateView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request):
        serializer = PackRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            res = validate_pack_request(
                source_group_id=str(data["source_group_id"]) if data.get("source_group_id") else None,
                source_bu_ids=[str(i) for i in data.get("source_bu_ids") or []],
                target_group_id=str(data["target_group_id"]),
                suppress_transactions=data.get("suppress_transactions", False),
                reporting_backup_set=data.get("reporting_backup_set", False),
                actor=request.user,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "valid": res["valid"],
                "issues": res["issues"],
                "warnings": res["warnings"],
                "source_group": {
                    "id": str(res["source_group"].id),
                    "code": res["source_group"].code,
                    "name": res["source_group"].name,
                },
                "target_group": {
                    "id": str(res["target_group"].id),
                    "code": res["target_group"].code,
                    "name": res["target_group"].name,
                    "group_type": res["target_group"].group_type,
                    "group_type_display": res["target_group"].get_group_type_display(),
                },
                "source_units": [
                    {
                        "id": str(u.id),
                        "code": u.code,
                        "name": u.name,
                        "has_posted_transactions": u.has_posted_transactions,
                    }
                    for u in res["source_units"]
                ],
                "storage_architecture_note": res["storage_architecture_note"],
            }
        )


class PackExecuteView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request):
        serializer = PackRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            manifest = start_pack_job(
                source_group_id=str(data["source_group_id"]) if data.get("source_group_id") else None,
                source_bu_ids=[str(i) for i in data.get("source_bu_ids") or []],
                target_group_id=str(data["target_group_id"]),
                suppress_transactions=data.get("suppress_transactions", False),
                reporting_backup_set=data.get("reporting_backup_set", False),
                comment=data.get("comment", ""),
                execute_inline=data.get("execute_inline", False),
                actor=request.user,
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        refreshed = PackManifest.objects.select_related(
            "operation_job", "operation_job__requested_by", "requested_by"
        ).get(id=manifest.id)
        return Response(serialize_pack_manifest(refreshed), status=status.HTTP_202_ACCEPTED)


class ConvertStoreGroupValidateView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request, group_id):
        grp = BusinessUnitGroup.objects.select_related("domain", "domain__organization").filter(id=group_id).first()
        if grp is None:
            return Response({"detail": "Business unit group not found."}, status=status.HTTP_404_NOT_FOUND)
        if not is_platform_admin(request.user) and getattr(request.user, "organization_id", None) != grp.domain.organization_id:
            return Response({"detail": "Cross-organization conversion access is denied."}, status=status.HTTP_403_FORBIDDEN)
        try:
            res = validate_convert_store_to_live(group=grp, actor=request.user)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response(res)


class ConvertStoreGroupToLiveView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, group_id):
        grp = BusinessUnitGroup.objects.select_related("domain", "domain__organization").filter(id=group_id).first()
        if grp is None:
            return Response({"detail": "Business unit group not found."}, status=status.HTTP_404_NOT_FOUND)
        if not is_platform_admin(request.user) and getattr(request.user, "organization_id", None) != grp.domain.organization_id:
            return Response({"detail": "Cross-organization conversion access is denied."}, status=status.HTTP_403_FORBIDDEN)

        serializer = ConvertStoreToLiveSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            result = convert_store_group_to_live(
                group=grp,
                confirm_convert=data.get("confirm_convert", False),
                comment=data.get("comment", ""),
                actor=request.user,
                request=request,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

        return Response(result)
