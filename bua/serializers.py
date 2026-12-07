"""bua/serializers.py — Serializers for Phase 1 BUA Dashboard, Sessions, and Audit."""
from __future__ import annotations

from django.utils import timezone
from rest_framework import serializers

from .models import (
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitGroup,
    ConnectionStatus,
    Domain,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
    SetupStatus,
    validate_bu_code,
)


def _format_action_datetime(dt):
    if not dt:
        return None, None
    local_dt = timezone.localtime(dt)
    return local_dt.strftime("%Y-%m-%d"), local_dt.strftime("%H:%M:%S")


class BusinessUnitNodeSerializer(serializers.ModelSerializer):
    entity_type = serializers.SerializerMethodField()
    business_unit_group = serializers.CharField(source="group.name", read_only=True)
    business_unit_code = serializers.CharField(source="code", read_only=True)
    group_type = serializers.CharField(source="group.group_type", read_only=True)
    group_type_display = serializers.CharField(source="group.get_group_type_display", read_only=True)
    status = serializers.CharField(source="connection_status", read_only=True)
    status_display = serializers.CharField(source="get_connection_status_display", read_only=True)
    setup_status_display = serializers.CharField(source="get_setup_status_display", read_only=True)
    synchronisation_required = serializers.BooleanField(source="sync_required", read_only=True)
    active_operators = serializers.SerializerMethodField()
    ssc_connectivity_display = serializers.CharField(
        source="get_ssc_connectivity_status_display", read_only=True
    )
    action_code = serializers.CharField(source="last_action_code", read_only=True)
    action_date = serializers.SerializerMethodField()
    action_time = serializers.SerializerMethodField()
    comment = serializers.CharField(source="last_action_comment", read_only=True)
    allowed_actions = serializers.SerializerMethodField()

    class Meta:
        model = BusinessUnit
        fields = [
            "id",
            "entity_type",
            "domain_id",
            "group_id",
            "business_unit_group",
            "business_unit_code",
            "code",
            "name",
            "description",
            "group_type",
            "group_type_display",
            "is_live_environment",
            "status",
            "status_display",
            "setup_status",
            "setup_status_display",
            "synchronisation_required",
            "sync_reason",
            "active_operators",
            "ssc_active",
            "ssc_connectivity_status",
            "ssc_connectivity_display",
            "action_code",
            "action_date",
            "action_time",
            "comment",
            "language_code",
            "language_description",
            "has_posted_transactions",
            "allowed_actions",
        ]

    def get_entity_type(self, obj) -> str:
        return "BUSINESS_UNIT"

    def get_active_operators(self, obj) -> int:
        bu_counts = self.context.get("bu_counts", {})
        return bu_counts.get(obj.id, 0)

    def get_action_date(self, obj):
        date_str, _ = _format_action_datetime(obj.last_action_at)
        return date_str

    def get_action_time(self, obj):
        _, time_str = _format_action_datetime(obj.last_action_at)
        return time_str

    def get_allowed_actions(self, obj) -> list[str]:
        caps = self.context.get("capabilities", {})
        actions = []
        if caps.get("can_amend_bu"):
            actions.append("amend")
        if caps.get("can_copy_bu"):
            actions.append("copy")
        if caps.get("can_change_status"):
            actions.append("status")
        if caps.get("can_synchronize_bu") and obj.sync_required:
            actions.append("synchronize")
        if caps.get("can_generate_report"):
            actions.append("report")
        return actions


class BusinessUnitGroupNodeSerializer(serializers.ModelSerializer):
    entity_type = serializers.SerializerMethodField()
    business_unit_group = serializers.CharField(source="name", read_only=True)
    business_unit_code = serializers.SerializerMethodField()
    group_type_display = serializers.CharField(source="get_group_type_display", read_only=True)
    status = serializers.CharField(source="connection_status", read_only=True)
    status_display = serializers.CharField(source="get_connection_status_display", read_only=True)
    synchronisation_required = serializers.BooleanField(source="sync_required", read_only=True)
    active_operators = serializers.SerializerMethodField()
    ssc_connectivity_display = serializers.CharField(
        source="get_ssc_connectivity_status_display", read_only=True
    )
    action_code = serializers.CharField(source="last_action_code", read_only=True)
    action_date = serializers.SerializerMethodField()
    action_time = serializers.SerializerMethodField()
    comment = serializers.CharField(source="last_action_comment", read_only=True)
    business_unit_count = serializers.SerializerMethodField()
    max_business_units = serializers.SerializerMethodField()
    business_units = serializers.SerializerMethodField()
    allowed_actions = serializers.SerializerMethodField()

    class Meta:
        model = BusinessUnitGroup
        fields = [
            "id",
            "entity_type",
            "domain_id",
            "code",
            "name",
            "business_unit_group",
            "business_unit_code",
            "group_type",
            "group_type_display",
            "status",
            "status_display",
            "synchronisation_required",
            "sync_reason",
            "active_operators",
            "ssc_active",
            "ssc_connectivity_status",
            "ssc_connectivity_display",
            "action_code",
            "action_date",
            "action_time",
            "comment",
            "language_code",
            "language_description",
            "business_unit_count",
            "max_business_units",
            "allowed_actions",
            "business_units",
        ]

    def get_entity_type(self, obj) -> str:
        return "GROUP"

    def get_business_unit_code(self, obj) -> str:
        return obj.code

    def get_active_operators(self, obj) -> int:
        group_counts = self.context.get("group_counts", {})
        return group_counts.get(obj.id, 0)

    def get_action_date(self, obj):
        date_str, _ = _format_action_datetime(obj.last_action_at)
        return date_str

    def get_action_time(self, obj):
        _, time_str = _format_action_datetime(obj.last_action_at)
        return time_str

    def get_business_unit_count(self, obj) -> int:
        total_counts = self.context.get("group_bu_totals", {})
        return total_counts.get(obj.id, 0)

    def get_max_business_units(self, obj) -> int:
        return MAX_BUSINESS_UNITS_PER_GROUP

    def get_business_units(self, obj):
        units_map = self.context.get("units_by_group", {})
        units = units_map.get(obj.id, [])
        return BusinessUnitNodeSerializer(units, many=True, context=self.context).data

    def get_allowed_actions(self, obj) -> list[str]:
        caps = self.context.get("capabilities", {})
        actions = []
        if caps.get("can_create_bu") and self.get_business_unit_count(obj) < MAX_BUSINESS_UNITS_PER_GROUP:
            actions.append("create_bu")
        if caps.get("can_amend_group"):
            actions.append("amend")
        if caps.get("can_change_status"):
            actions.append("status")
        if caps.get("can_generate_report"):
            actions.append("report")
        return actions


class DomainNodeSerializer(serializers.ModelSerializer):
    entity_type = serializers.SerializerMethodField()
    organization_id = serializers.UUIDField(read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    organization_code = serializers.CharField(source="organization.code", read_only=True)
    business_unit_group = serializers.CharField(source="name", read_only=True)
    business_unit_code = serializers.CharField(source="code", read_only=True)
    group_type = serializers.SerializerMethodField()
    group_type_display = serializers.SerializerMethodField()
    status = serializers.CharField(source="connection_status", read_only=True)
    status_display = serializers.CharField(source="get_connection_status_display", read_only=True)
    synchronisation_required = serializers.BooleanField(source="sync_required", read_only=True)
    active_operators = serializers.SerializerMethodField()
    ssc_connectivity_display = serializers.CharField(
        source="get_ssc_connectivity_status_display", read_only=True
    )
    action_code = serializers.CharField(source="last_action_code", read_only=True)
    action_date = serializers.SerializerMethodField()
    action_time = serializers.SerializerMethodField()
    comment = serializers.CharField(source="last_action_comment", read_only=True)
    allowed_actions = serializers.SerializerMethodField()

    class Meta:
        model = Domain
        fields = [
            "id",
            "entity_type",
            "organization_id",
            "organization_name",
            "organization_code",
            "code",
            "name",
            "business_unit_group",
            "business_unit_code",
            "group_type",
            "group_type_display",
            "status",
            "status_display",
            "synchronisation_required",
            "sync_reason",
            "active_operators",
            "ssc_active",
            "ssc_connectivity_status",
            "ssc_connectivity_display",
            "action_code",
            "action_date",
            "action_time",
            "comment",
            "language_code",
            "language_description",
            "allowed_actions",
        ]

    def get_entity_type(self, obj) -> str:
        return "DOMAIN"

    def get_group_type(self, obj) -> str:
        return "DOMAIN"

    def get_group_type_display(self, obj) -> str:
        return "Domain"

    def get_active_operators(self, obj) -> int:
        domain_counts = self.context.get("domain_counts", {})
        return domain_counts.get(obj.id, 0)

    def get_action_date(self, obj):
        date_str, _ = _format_action_datetime(obj.last_action_at)
        return date_str

    def get_action_time(self, obj):
        _, time_str = _format_action_datetime(obj.last_action_at)
        return time_str

    def get_allowed_actions(self, obj) -> list[str]:
        caps = self.context.get("capabilities", {})
        actions = []
        if caps.get("can_create_group"):
            actions.append("create_group")
        if caps.get("can_change_status"):
            actions.append("status")
        if caps.get("can_generate_report"):
            actions.append("report")
        return actions


class StatusTransitionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=ConnectionStatus.choices)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    force_disconnect = serializers.BooleanField(required=False, default=False)


class SessionHeartbeatSerializer(serializers.Serializer):
    session_key = serializers.CharField(max_length=64)
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    business_unit_id = serializers.UUIDField(required=False, allow_null=True)


class SessionDisconnectSerializer(serializers.Serializer):
    session_key = serializers.CharField(max_length=64)
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    business_unit_id = serializers.UUIDField(required=False, allow_null=True)


class BUAAuditLogSerializer(serializers.ModelSerializer):
    action_date = serializers.SerializerMethodField()
    action_time = serializers.SerializerMethodField()

    class Meta:
        model = BUAAuditLog
        fields = [
            "id",
            "organization_id",
            "domain_id",
            "entity_type",
            "entity_id",
            "entity_code",
            "action_code",
            "action_description",
            "operator_email",
            "occurred_at",
            "action_date",
            "action_time",
            "previous_values",
            "new_values",
            "comment",
            "result",
            "is_cross_organization",
        ]

    def get_action_date(self, obj):
        date_str, _ = _format_action_datetime(obj.occurred_at)
        return date_str

    def get_action_time(self, obj):
        _, time_str = _format_action_datetime(obj.occurred_at)
        return time_str


# ── Phase 2 Serializers ──────────────────────────────────────────────────────


class BusinessUnitGroupCreateSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=150)
    group_type = serializers.ChoiceField(choices=GroupType.choices)
    connection_status = serializers.ChoiceField(choices=ConnectionStatus.choices, required=False)
    language_code = serializers.CharField(max_length=16, required=False, default="en-GB")
    language_description = serializers.CharField(max_length=80, required=False, default="English")
    ssc_active = serializers.BooleanField(required=False, default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BusinessUnitGroupAmendSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=20, required=False)
    name = serializers.CharField(max_length=150, required=False)
    group_type = serializers.ChoiceField(choices=GroupType.choices, required=False)
    language_code = serializers.CharField(max_length=16, required=False)
    language_description = serializers.CharField(max_length=80, required=False)
    ssc_active = serializers.BooleanField(required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BusinessUnitCreateSerializer(serializers.Serializer):
    group_id = serializers.UUIDField()
    code = serializers.CharField(max_length=3)
    name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    description = serializers.CharField(required=False, allow_blank=True, default="")
    language_code = serializers.CharField(max_length=16, required=False, default="en-GB")
    language_description = serializers.CharField(max_length=80, required=False, default="English")
    ssc_active = serializers.BooleanField(required=False, default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate_code(self, value):
        try:
            return validate_bu_code(value)
        except Exception as exc:
            raise serializers.ValidationError(getattr(exc, "message", str(exc)))

    def validate(self, attrs):
        if not (attrs.get("name") or "").strip() and not (attrs.get("description") or "").strip():
            raise serializers.ValidationError("Business unit description or name is required.")
        return attrs


class BusinessUnitAmendSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=10, required=False)
    group_id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=150, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    language_code = serializers.CharField(max_length=16, required=False)
    language_description = serializers.CharField(max_length=80, required=False)
    ssc_active = serializers.BooleanField(required=False)
    setup_status = serializers.ChoiceField(choices=SetupStatus.choices, required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BusinessUnitCopySerializer(serializers.Serializer):
    source_business_unit_id = serializers.UUIDField()
    destination_group_id = serializers.UUIDField()
    new_code = serializers.CharField(max_length=3)
    new_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    new_description = serializers.CharField(required=False, allow_blank=True, default="")
    copy_configuration = serializers.BooleanField(required=False, default=True)
    copy_transaction_data = serializers.BooleanField(required=False, default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate_new_code(self, value):
        try:
            return validate_bu_code(value)
        except Exception as exc:
            raise serializers.ValidationError(getattr(exc, "message", str(exc)))

    def validate(self, attrs):
        if not (attrs.get("new_name") or "").strip() and not (attrs.get("new_description") or "").strip():
            raise serializers.ValidationError("New business unit name or description is required.")
        return attrs


class BusinessUnitDetailSerializer(BusinessUnitNodeSerializer):
    copied_from_id = serializers.UUIDField(read_only=True)
    copied_from_code = serializers.SerializerMethodField()
    is_operationally_ready = serializers.SerializerMethodField()
    organization_id = serializers.UUIDField(source="domain.organization_id", read_only=True)
    organization_name = serializers.CharField(source="domain.organization.name", read_only=True)
    domain_name = serializers.CharField(source="domain.name", read_only=True)

    class Meta(BusinessUnitNodeSerializer.Meta):
        fields = BusinessUnitNodeSerializer.Meta.fields + [
            "organization_id",
            "organization_name",
            "domain_name",
            "copied_from_id",
            "copied_from_code",
            "copy_metadata",
            "is_operationally_ready",
            "created_at",
            "updated_at",
        ]

    def get_copied_from_code(self, obj):
        return obj.copied_from.code if obj.copied_from_id else None

    def get_is_operationally_ready(self, obj) -> bool:
        return bool(
            obj.is_live_environment
            and obj.setup_status == SetupStatus.READY
            and obj.connection_status == ConnectionStatus.ONLINE
        )
