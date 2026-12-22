"""
bua/views_advanced.py

Phase 6 Extension (Stage 7) — Advanced Business Unit Administration API Views:
  - Referential Integrity Check & Error Investigation
  - Enable Trusted Constraints (inspect + VALIDATE CONSTRAINT)
  - Clear Work Tables (retention policies, dry-run preview & execution)
  - Housekeeping (safe non-destructive sweeps)
  - Amend Base Language (Domain language switch & preview)
  - Localization Descriptions & Update Base Language Descriptions
  - Recreate Missing Foreign Keys (Domain or single BU only)
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import BusinessUnit, BusinessUnitGroup, Domain, LocalizationObjectType
from .permissions import CanAdministerBUA, CanViewBUADashboard, is_platform_admin, scope_domains_for_user
from .services import ConflictError
from .services_advanced import (
    _inspect_db_constraints,
    amend_base_language,
    enable_trusted_constraints,
    execute_clear_work_tables,
    execute_housekeeping,
    execute_update_base_language_descriptions,
    get_housekeeping_preview,
    get_integrity_issues_for_job,
    get_work_table_cleanup_preview,
    inspect_foreign_keys,
    list_localization_texts,
    preview_amend_base_language,
    preview_update_base_language_descriptions,
    recreate_missing_foreign_keys,
    run_referential_integrity_check,
    save_localization_text,
)


def _validation_error_payload(exc: ValidationError) -> dict:
    if hasattr(exc, "message_dict"):
        return exc.message_dict
    if hasattr(exc, "messages"):
        return {"detail": " ".join(str(m) for m in exc.messages)}
    return {"detail": str(exc)}


def _resolve_target_domain(request) -> Domain:
    org_id = request.query_params.get("organization_id") or (
        request.data.get("organization_id") if isinstance(request.data, dict) else None
    )
    if org_id and not is_platform_admin(request.user):
        if str(getattr(request.user, "organization_id", "")) != str(org_id):
            raise PermissionDenied("Cross-organization administration access is denied.")

    domains = scope_domains_for_user(request.user, organization_id=org_id)
    domain = domains.first()
    if domain is None:
        raise ValidationError({"organization_id": "No authorized Domain found."})
    return domain


def _resolve_group(domain: Domain, group_id) -> BusinessUnitGroup | None:
    if not group_id:
        return None
    grp = BusinessUnitGroup.objects.filter(id=group_id).first()
    if grp is None:
        raise ValidationError({"group_id": "Business unit group not found."})
    if grp.domain_id != domain.id:
        raise PermissionDenied("Cross-organization group access is denied.")
    return grp


def _resolve_bu(domain: Domain, bu_id) -> BusinessUnit | None:
    if not bu_id:
        return None
    bu = BusinessUnit.objects.select_related("group").filter(id=bu_id).first()
    if bu is None:
        raise ValidationError({"business_unit_id": "Business unit not found."})
    if bu.domain_id != domain.id:
        raise PermissionDenied("Cross-organization business unit access is denied.")
    return bu


# ── Serializers ──────────────────────────────────────────────────────────────


class ReferentialIntegrityRequestSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    scope_type = serializers.ChoiceField(choices=["DOMAIN", "GROUP", "BUSINESS_UNIT"], default="DOMAIN")
    group_id = serializers.UUIDField(required=False, allow_null=True)
    business_unit_id = serializers.UUIDField(required=False, allow_null=True)
    auto_flag_sync = serializers.BooleanField(default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class ClearWorkTablesRequestSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    business_unit_id = serializers.UUIDField(required=False, allow_null=True)
    dry_run = serializers.BooleanField(default=True)
    confirm_execute = serializers.BooleanField(default=False)
    selected_keys = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    transfer_desk_days = serializers.IntegerField(min_value=0, max_value=3650, required=False)
    reconciliation_mgr_days = serializers.IntegerField(min_value=0, max_value=3650, required=False)
    control_desk_days = serializers.IntegerField(min_value=0, max_value=3650, required=False)
    control_desk_interface_days = serializers.IntegerField(min_value=0, max_value=3650, required=False)
    stale_session_days = serializers.IntegerField(min_value=0, max_value=3650, required=False)
    expired_lock_days = serializers.IntegerField(min_value=0, max_value=3650, required=False)
    draft_sync_days = serializers.IntegerField(min_value=0, max_value=3650, required=False)
    is_scheduled = serializers.BooleanField(required=False)


class HousekeepingRequestSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    selected_keys = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class AmendBaseLanguageSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    language_code = serializers.CharField(max_length=16)
    language_description = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    propagate_to_units = serializers.BooleanField(default=False)
    confirm_change = serializers.BooleanField(default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class LocalizationTextSaveSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    language_code = serializers.CharField(max_length=16, required=False, allow_blank=True, default="")
    object_type = serializers.ChoiceField(choices=LocalizationObjectType.choices, default=LocalizationObjectType.SYSTEM_DESCRIPTION)
    object_key = serializers.CharField(max_length=80)
    description = serializers.CharField(max_length=255)
    is_user_custom = serializers.BooleanField(default=True)


class UpdateBaseLanguageDescriptionsSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    target_language_code = serializers.CharField(max_length=16, required=False, allow_blank=True, default="")
    overwrite_custom = serializers.BooleanField(default=False)
    confirm_overwrite = serializers.BooleanField(default=False)
    preview = serializers.BooleanField(default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class RecreateForeignKeysSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    scope_type = serializers.CharField(max_length=20, default="DOMAIN")
    group_id = serializers.UUIDField(required=False, allow_null=True)
    business_unit_id = serializers.UUIDField(required=False, allow_null=True)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


# ── Views ────────────────────────────────────────────────────────────────────


class ReferentialIntegrityView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request):
        serializer = ReferentialIntegrityRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request)
            grp = _resolve_group(domain, data.get("group_id"))
            bu = _resolve_bu(domain, data.get("business_unit_id"))
            res = run_referential_integrity_check(
                domain=domain,
                scope_type=data["scope_type"],
                group=grp,
                business_unit=bu,
                auto_flag_sync=data.get("auto_flag_sync", False),
                comment=data.get("comment", ""),
                actor=request.user,
                request=request,
            )
            return Response(res)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class IntegrityIssuesView(APIView):
    permission_classes = [IsAuthenticated, CanViewBUADashboard]

    def get(self, request, job_id):
        try:
            domain = _resolve_target_domain(request)
            severity = (request.query_params.get("severity") or "").strip().upper()
            return Response(get_integrity_issues_for_job(job_id=job_id, domain=domain, severity=severity))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_404_NOT_FOUND)


class TrustedConstraintsView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request):
        try:
            _resolve_target_domain(request)
            return Response(_inspect_db_constraints())
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

    def post(self, request):
        try:
            domain = _resolve_target_domain(request)
            comment = (request.data.get("comment") or "") if isinstance(request.data, dict) else ""
            return Response(enable_trusted_constraints(domain=domain, comment=comment, actor=request.user, request=request))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class ClearWorkTablesView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
            bu = _resolve_bu(domain, request.query_params.get("business_unit_id"))
            return Response(get_work_table_cleanup_preview(domain=domain, business_unit=bu, actor=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

    def post(self, request):
        serializer = ClearWorkTablesRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request)
            bu = _resolve_bu(domain, data.get("business_unit_id"))
            policy_fields = {
                k: data[k]
                for k in (
                    "transfer_desk_days",
                    "reconciliation_mgr_days",
                    "control_desk_days",
                    "control_desk_interface_days",
                    "stale_session_days",
                    "expired_lock_days",
                    "draft_sync_days",
                    "is_scheduled",
                )
                if k in data
            }
            res = execute_clear_work_tables(
                domain=domain,
                business_unit=bu,
                policy_updates=policy_fields,
                selected_keys=data.get("selected_keys"),
                dry_run=data.get("dry_run", True),
                confirm_execute=data.get("confirm_execute", False),
                comment=data.get("comment", ""),
                actor=request.user,
                request=request,
            )
            return Response(res)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class HousekeepingView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
            return Response(get_housekeeping_preview(domain=domain, actor=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

    def post(self, request):
        serializer = HousekeepingRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request)
            return Response(
                execute_housekeeping(
                    domain=domain,
                    selected_keys=data.get("selected_keys"),
                    comment=data.get("comment", ""),
                    actor=request.user,
                    request=request,
                )
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class AmendBaseLanguageView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
            target = request.query_params.get("target_language_code", "")
            return Response(preview_amend_base_language(domain=domain, target_language_code=target, actor=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

    def post(self, request):
        serializer = AmendBaseLanguageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request)
            return Response(
                amend_base_language(
                    domain=domain,
                    language_code=data["language_code"],
                    language_description=data.get("language_description", ""),
                    propagate_to_units=data.get("propagate_to_units", False),
                    confirm_change=data.get("confirm_change", False),
                    comment=data.get("comment", ""),
                    actor=request.user,
                    request=request,
                )
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class LocalizationTextView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
            lang = request.query_params.get("language_code", "")
            return Response(
                {
                    "domain_language_code": domain.language_code,
                    "domain_language_description": domain.language_description,
                    "results": list_localization_texts(domain=domain, language_code=lang),
                }
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

    def post(self, request):
        serializer = LocalizationTextSaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request)
            saved = save_localization_text(
                domain=domain,
                language_code=data.get("language_code", ""),
                object_type=data["object_type"],
                object_key=data["object_key"],
                description=data["description"],
                is_user_custom=data.get("is_user_custom", True),
                actor=request.user,
                request=request,
            )
            return Response(saved, status=status.HTTP_201_CREATED)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class UpdateBaseLanguageDescriptionsView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def post(self, request):
        serializer = UpdateBaseLanguageDescriptionsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request)
            if data.get("preview"):
                return Response(
                    preview_update_base_language_descriptions(
                        domain=domain,
                        target_language_code=data.get("target_language_code", ""),
                        overwrite_custom=data.get("overwrite_custom", False),
                        actor=request.user,
                    )
                )
            return Response(
                execute_update_base_language_descriptions(
                    domain=domain,
                    target_language_code=data.get("target_language_code", ""),
                    overwrite_custom=data.get("overwrite_custom", False),
                    confirm_overwrite=data.get("confirm_overwrite", False),
                    comment=data.get("comment", ""),
                    actor=request.user,
                    request=request,
                )
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)


class RecreateForeignKeysView(APIView):
    permission_classes = [IsAuthenticated, CanAdministerBUA]

    def get(self, request):
        try:
            domain = _resolve_target_domain(request)
            scope_type = request.query_params.get("scope_type", "DOMAIN")
            bu = _resolve_bu(domain, request.query_params.get("business_unit_id"))
            return Response(inspect_foreign_keys(domain=domain, scope_type=scope_type, business_unit=bu, actor=request.user))
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)

    def post(self, request):
        serializer = RecreateForeignKeysSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            domain = _resolve_target_domain(request)
            bu = _resolve_bu(domain, data.get("business_unit_id"))
            return Response(
                recreate_missing_foreign_keys(
                    domain=domain,
                    scope_type=data.get("scope_type", "DOMAIN"),
                    business_unit=bu,
                    comment=data.get("comment", ""),
                    actor=request.user,
                    request=request,
                )
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ConflictError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValidationError as exc:
            return Response(_validation_error_payload(exc), status=status.HTTP_400_BAD_REQUEST)
