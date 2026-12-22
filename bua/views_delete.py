"""
bua/views_delete.py

Phase 6 Extension (Stage 6) API views:
  - Pre-deletion dependency assessment report
  - Two-step confirmed Business Unit deletion with mandatory backup reference
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import BusinessUnit
from .permissions import CanAdministerBUA, is_platform_admin
from .services import ConflictError
from .services_delete import assess_business_unit_deletion, delete_business_unit_controlled


class BusinessUnitDeleteConfirmSerializer(serializers.Serializer):
    confirm_code = serializers.CharField(max_length=10)
    confirm_acknowledge = serializers.BooleanField(default=False)
    backup_confirmed = serializers.BooleanField(default=False)
    backup_reference = serializers.CharField(max_length=120, allow_blank=True, default="")
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


def _validation_error_payload(exc: ValidationError) -> dict:
    if hasattr(exc, "message_dict"):
        return exc.message_dict
    if hasattr(exc, "messages"):
        return {"detail": " ".join(str(m) for m in exc.messages)}
    return {"detail": str(exc)}


def _get_scoped_bu(user, bu_id) -> BusinessUnit | None:
    bu = BusinessUnit.objects.select_related("domain", "domain__organization", "group").filter(id=bu_id).first()
    if bu is None:
        return None
    if not is_platform_admin(user) and getattr(user, "organization_id", None) != bu.domain.organization_id:
        raise PermissionDenied("Cross-organization deletion access is denied.")
    return bu


class BusinessUnitDeleteAssessView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def _handle(self, request, bu_id):
        try:
            bu = _get_scoped_bu(request.user, bu_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if bu is None:
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            return Response(assess_business_unit_deletion(bu=bu, actor=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

    def get(self, request, bu_id):
        return self._handle(request, bu_id)

    def post(self, request, bu_id):
        return self._handle(request, bu_id)


class BusinessUnitDeleteConfirmView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request, bu_id):
        try:
            bu = _get_scoped_bu(request.user, bu_id)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        if bu is None:
            return Response({"detail": "Business unit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = BusinessUnitDeleteConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            res = delete_business_unit_controlled(
                bu=bu,
                confirm_code=data["confirm_code"],
                confirm_acknowledge=data.get("confirm_acknowledge", False),
                backup_confirmed=data.get("backup_confirmed", False),
                backup_reference=data.get("backup_reference", ""),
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

        return Response(res)
