"""bua/serializers.py — Serializers for Phase 1 BUA Dashboard, Sessions, and Audit."""
from __future__ import annotations

from django.utils import timezone
from rest_framework import serializers

from .models import (
    AccountReference,
    AccountTypeChoice,
    AddressDesignation,
    AddressRecord,
    ArchiveDesignation,
    ArchiveFailureReason,
    ArchiveJob,
    BUAAuditLog,
    BUDGET_LEDGER_CHOICES,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitConfig,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    BusinessUnitOperationLock,
    BusinessUnitUserAccess,
    ConnectionStatus,
    CurrencyCode,
    CurrencyDailyRate,
    CurrencyPeriodRate,
    DataAccessGroup,
    DataAccessGroupMember,
    PackManifest,
    DateFormatChoice,
    Domain,
    FinancialCalendar,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
    MemoPostRule,
    MonthFormatChoice,
    OperationLockType,
    PaymentMethod,
    PaymentMethodDirection,
    PaymentTermsGroup,
    SetupStatus,
    SyncConflictItem,
    SyncJob,
    SyncObjectResult,
    SyncObjectSummary,
    SyncResolutionChoice,
    SyncTargetMode,
    V1BalancingMode,
    V1PostRule,
    V2BalancingMode,
    V2PostRule,
    V3BalancingMode,
    V3PostRule,
    V3ValueType,
    V4BalancingMode,
    V4CurrencyMode,
    V4PostRule,
    V5PostRule,
    validate_bu_code,
)
from .permissions import is_bua_admin
from .services import evaluate_payment_drive, format_bu_date, format_bu_number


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
    is_live_environment = serializers.BooleanField(read_only=True)
    archive_designation_display = serializers.CharField(
        source="get_archive_designation_display", read_only=True
    )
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
    lookup_code = serializers.SerializerMethodField()
    short_heading = serializers.SerializerMethodField()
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
            "lookup_code",
            "short_heading",
            "group_type",
            "group_type_display",
            "is_live_environment",
            "archive_designation",
            "archive_designation_display",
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

    def get_lookup_code(self, obj) -> str:
        bun = getattr(obj, "bun_config", None)
        return bun.lookup_code if bun is not None else ""

    def get_short_heading(self, obj) -> str:
        bun = getattr(obj, "bun_config", None)
        return bun.short_heading if bun is not None else ""

    def get_allowed_actions(self, obj) -> list[str]:
        caps = self.context.get("capabilities", {})
        actions = []
        if caps.get("can_amend_bu"):
            actions.append("amend")
        if caps.get("can_copy_bu"):
            actions.append("copy")
        if caps.get("can_move_bu"):
            actions.append("move")
        if caps.get("can_change_status"):
            actions.append("status")
        if caps.get("can_take_offline") and obj.connection_status != ConnectionStatus.OFFLINE:
            actions.append("take_offline")
        if caps.get("can_put_online") and obj.connection_status != ConnectionStatus.ONLINE:
            actions.append("put_online")
        if caps.get("can_synchronize_bu"):
            actions.append("synchronize")
        if caps.get("can_archive_bu") and (
            obj.is_live_environment or obj.archive_designation == ArchiveDesignation.ARCHIVE
        ):
            actions.append("archive")
        if caps.get("can_pack_bu") and obj.is_live_environment and obj.archive_designation != ArchiveDesignation.ARCHIVE:
            actions.append("pack")
        if caps.get("can_delete_bu"):
            actions.append("delete")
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
        if caps.get("can_rename_group"):
            actions.append("rename")
        if caps.get("can_change_status"):
            actions.append("status")
        if caps.get("can_take_offline"):
            actions.append("take_offline")
        if caps.get("can_put_online") and obj.group_type == GroupType.LIVE:
            actions.append("put_online")
        if caps.get("can_synchronize_bu"):
            actions.append("synchronize")
        if caps.get("can_pack_bu") and obj.group_type == GroupType.LIVE:
            actions.append("pack")
        if caps.get("can_convert_store_group") and obj.group_type in (GroupType.STORE, GroupType.PACKED_STORE):
            actions.append("convert_to_live")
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
            "group_code_snapshot",
            "target_group_code",
            "target_bu_code",
            "source_environment",
            "target_environment",
            "post_action_status",
            "operation_job_id",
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


# ── Phase 3 Serializers ──────────────────────────────────────────────────────


class FinancialCalendarSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinancialCalendar
        fields = [
            "id",
            "domain_id",
            "code",
            "name",
            "fiscal_year",
            "fiscal_year_start_date",
            "period_count",
            "current_open_period",
            "is_active",
        ]
        read_only_fields = ["id", "domain_id"]


class FinancialCalendarCreateSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=150)
    fiscal_year = serializers.IntegerField(min_value=1900, max_value=2200, default=2026)
    fiscal_year_start_date = serializers.DateField(required=False, allow_null=True, default=None)
    period_count = serializers.IntegerField(min_value=1, max_value=999, default=12)
    current_open_period = serializers.IntegerField(min_value=1, max_value=999, default=1)
    is_active = serializers.BooleanField(default=True)


class GeneralEntriesInputSerializer(serializers.Serializer):
    pivot_currency = serializers.IntegerField(required=False)
    data_access_group_id = serializers.UUIDField(required=False, allow_null=True)
    primary_budget_ledger = serializers.CharField(max_length=1, required=False, allow_blank=True)
    purchase_commitment_ledger = serializers.CharField(max_length=1, required=False, allow_blank=True)
    expected_revenue_ledger = serializers.CharField(max_length=1, required=False, allow_blank=True)
    financial_calendar_id = serializers.UUIDField(required=False, allow_null=True)
    max_periods = serializers.IntegerField(min_value=1, max_value=999, required=False)
    form_background_color = serializers.CharField(max_length=7, required=False)
    allow_duplicate_coa_names = serializers.BooleanField(required=False)
    allow_duplicate_customer_names = serializers.BooleanField(required=False)
    allow_duplicate_supplier_names = serializers.BooleanField(required=False)
    decimal_separator = serializers.CharField(max_length=1, trim_whitespace=False, required=False)
    thousand_separator = serializers.CharField(max_length=1, trim_whitespace=False, required=False)
    order_fulfilment_decimal_places = serializers.IntegerField(min_value=0, max_value=5, required=False)
    date_format = serializers.ChoiceField(choices=DateFormatChoice.choices, required=False)
    month_format = serializers.ChoiceField(choices=MonthFormatChoice.choices, required=False)
    date_separator = serializers.CharField(max_length=1, trim_whitespace=False, required=False)
    archive_to_bu_id = serializers.UUIDField(required=False, allow_null=True)
    payment_drive_path = serializers.CharField(max_length=500, required=False, allow_blank=True)
    # System-controlled flag: included only so explicit attempts to amend it are rejected cleanly
    data_archived = serializers.BooleanField(required=False)


class Value1InputSerializer(serializers.Serializer):
    v1_name = serializers.CharField(max_length=80, required=False)
    v1_currency_code = serializers.CharField(max_length=3, required=False, allow_blank=True)
    v1_post_rule = serializers.ChoiceField(choices=V1PostRule.choices, required=False)
    v1_decimal_places = serializers.IntegerField(min_value=0, max_value=3, required=False)
    v1_balancing_mode = serializers.ChoiceField(choices=V1BalancingMode.choices, required=False)
    v1_rounding_threshold = serializers.DecimalField(max_digits=18, decimal_places=4, required=False)
    v1_credit_account_code = serializers.CharField(max_length=32, required=False, allow_blank=True)
    v1_debit_account_code = serializers.CharField(max_length=32, required=False, allow_blank=True)


class Value2InputSerializer(serializers.Serializer):
    v2_name = serializers.CharField(max_length=80, required=False)
    v2_post_rule = serializers.ChoiceField(choices=V2PostRule.choices, required=False)
    v2_balancing_mode = serializers.ChoiceField(choices=V2BalancingMode.choices, required=False)
    v2_credit_account_code = serializers.CharField(max_length=32, required=False, allow_blank=True)
    v2_debit_account_code = serializers.CharField(max_length=32, required=False, allow_blank=True)


class Value3InputSerializer(serializers.Serializer):
    v3_value_type = serializers.ChoiceField(choices=V3ValueType.choices, required=False)
    v3_name = serializers.CharField(max_length=80, required=False)
    v3_currency_code = serializers.CharField(max_length=3, required=False, allow_blank=True)
    v3_post_rule = serializers.ChoiceField(choices=V3PostRule.choices, required=False)
    v3_decimal_places = serializers.IntegerField(min_value=0, max_value=3, required=False)
    v3_balancing_mode = serializers.ChoiceField(choices=V3BalancingMode.choices, required=False)
    v3_rounding_threshold = serializers.DecimalField(max_digits=18, decimal_places=4, required=False)
    v3_credit_account_code = serializers.CharField(max_length=32, required=False, allow_blank=True)
    v3_debit_account_code = serializers.CharField(max_length=32, required=False, allow_blank=True)


class Value4InputSerializer(serializers.Serializer):
    v4_enabled = serializers.BooleanField(required=False)
    v4_name = serializers.CharField(max_length=80, required=False)
    v4_currency_mode = serializers.ChoiceField(choices=V4CurrencyMode.choices, required=False)
    v4_currency_code = serializers.CharField(max_length=3, required=False, allow_blank=True)
    v4_post_rule = serializers.ChoiceField(choices=V4PostRule.choices, required=False)
    v4_decimal_places = serializers.IntegerField(min_value=0, max_value=3, required=False)
    v4_balancing_mode = serializers.ChoiceField(choices=V4BalancingMode.choices, required=False)
    v4_rounding_threshold = serializers.DecimalField(max_digits=18, decimal_places=4, required=False)
    v4_credit_account_code = serializers.CharField(max_length=32, required=False, allow_blank=True)
    v4_debit_account_code = serializers.CharField(max_length=32, required=False, allow_blank=True)


class Value5InputSerializer(serializers.Serializer):
    v5_enabled = serializers.BooleanField(required=False)
    v5_name = serializers.CharField(max_length=80, required=False)
    v5_currency_code = serializers.CharField(max_length=3, required=False, allow_blank=True)
    v5_rate_source_value = serializers.ChoiceField(choices=[1, 2, 3], required=False)
    v5_post_rule = serializers.ChoiceField(choices=V5PostRule.choices, required=False)


class MemoInputSerializer(serializers.Serializer):
    memo_enabled = serializers.BooleanField(required=False)
    memo_name = serializers.CharField(max_length=80, required=False)
    memo_unit_label = serializers.CharField(max_length=24, required=False, allow_blank=True)
    memo_post_rule = serializers.ChoiceField(choices=MemoPostRule.choices, required=False)
    memo_decimal_places = serializers.IntegerField(min_value=0, max_value=3, required=False)


class BusinessUnitSetupPayloadSerializer(serializers.Serializer):
    header = BusinessUnitAmendSerializer(required=False)
    general_entries = GeneralEntriesInputSerializer(required=False)
    value1 = Value1InputSerializer(required=False)
    value2 = Value2InputSerializer(required=False)
    value3 = Value3InputSerializer(required=False)
    value4 = Value4InputSerializer(required=False)
    value5 = Value5InputSerializer(required=False)
    memo = MemoInputSerializer(required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


def serialize_currency_values_1_to_3(cfg: BusinessUnitConfig) -> dict:
    return {
        "value1": {
            "v1_name": cfg.v1_name,
            "v1_currency_code": cfg.v1_currency_code,
            "v1_post_rule": cfg.v1_post_rule,
            "v1_decimal_places": cfg.v1_decimal_places,
            "v1_balancing_mode": cfg.v1_balancing_mode,
            "v1_rounding_threshold": str(cfg.v1_rounding_threshold),
            "v1_credit_account_code": cfg.v1_credit_account_code,
            "v1_debit_account_code": cfg.v1_debit_account_code,
        },
        "value2": {
            "v2_name": cfg.v2_name,
            "v2_post_rule": cfg.v2_post_rule,
            "v2_balancing_mode": cfg.v2_balancing_mode,
            "v2_credit_account_code": cfg.v2_credit_account_code,
            "v2_debit_account_code": cfg.v2_debit_account_code,
        },
        "value3": {
            "v3_value_type": cfg.v3_value_type,
            "v3_name": cfg.v3_name,
            "v3_currency_code": cfg.v3_currency_code,
            "v3_post_rule": cfg.v3_post_rule,
            "v3_decimal_places": cfg.v3_decimal_places,
            "v3_balancing_mode": cfg.v3_balancing_mode,
            "v3_rounding_threshold": str(cfg.v3_rounding_threshold),
            "v3_credit_account_code": cfg.v3_credit_account_code,
            "v3_debit_account_code": cfg.v3_debit_account_code,
        },
        "value4": {
            "v4_enabled": cfg.v4_enabled,
            "v4_name": cfg.v4_name,
            "v4_currency_mode": cfg.v4_currency_mode,
            "v4_currency_code": cfg.v4_currency_code,
            "v4_post_rule": cfg.v4_post_rule,
            "v4_decimal_places": cfg.v4_decimal_places,
            "v4_balancing_mode": cfg.v4_balancing_mode,
            "v4_rounding_threshold": str(cfg.v4_rounding_threshold),
            "v4_credit_account_code": cfg.v4_credit_account_code,
            "v4_debit_account_code": cfg.v4_debit_account_code,
        },
        "value5": {
            "v5_enabled": cfg.v5_enabled,
            "v5_name": cfg.v5_name,
            "v5_currency_code": cfg.v5_currency_code,
            "v5_rate_source_value": cfg.v5_rate_source_value,
            "v5_post_rule": cfg.v5_post_rule,
        },
        "memo": {
            "memo_enabled": cfg.memo_enabled,
            "memo_name": cfg.memo_name,
            "memo_unit_label": cfg.memo_unit_label,
            "memo_post_rule": cfg.memo_post_rule,
            "memo_decimal_places": cfg.memo_decimal_places,
        },
    }


class CurrencyCodeSerializer(serializers.ModelSerializer):
    class Meta:
        model = CurrencyCode
        fields = ["id", "domain_id", "code", "name", "decimal_places", "is_active"]
        read_only_fields = ["id", "domain_id"]


class CurrencyCodeCreateSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=3)
    name = serializers.CharField(max_length=100)
    decimal_places = serializers.IntegerField(min_value=0, max_value=3, default=2)
    is_active = serializers.BooleanField(default=True)


class CurrencyPeriodRateSerializer(serializers.ModelSerializer):
    rate = serializers.DecimalField(max_digits=20, decimal_places=8, coerce_to_string=True)

    class Meta:
        model = CurrencyPeriodRate
        fields = ["id", "domain_id", "from_currency", "to_currency", "fiscal_year", "period_number", "rate", "is_active"]
        read_only_fields = ["id", "domain_id"]


class CurrencyPeriodRateCreateSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    from_currency = serializers.CharField(max_length=3)
    to_currency = serializers.CharField(max_length=3)
    fiscal_year = serializers.IntegerField(min_value=1900, max_value=2200, default=2026)
    period_number = serializers.IntegerField(min_value=1, max_value=999)
    rate = serializers.DecimalField(max_digits=20, decimal_places=8)
    is_active = serializers.BooleanField(default=True)


class CurrencyDailyRateSerializer(serializers.ModelSerializer):
    rate = serializers.DecimalField(max_digits=20, decimal_places=8, coerce_to_string=True)

    class Meta:
        model = CurrencyDailyRate
        fields = ["id", "domain_id", "from_currency", "to_currency", "effective_date", "rate", "is_active"]
        read_only_fields = ["id", "domain_id"]


class CurrencyDailyRateCreateSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    from_currency = serializers.CharField(max_length=3)
    to_currency = serializers.CharField(max_length=3)
    effective_date = serializers.DateField()
    rate = serializers.DecimalField(max_digits=20, decimal_places=8)
    is_active = serializers.BooleanField(default=True)


class AccountReferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccountReference
        fields = ["id", "domain_id", "business_unit_id", "account_code", "name", "account_type", "is_memo", "is_active"]
        read_only_fields = ["id", "domain_id"]


class AccountReferenceCreateSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    business_unit_id = serializers.UUIDField(required=False, allow_null=True)
    account_code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=150)
    account_type = serializers.ChoiceField(choices=AccountTypeChoice.choices, default=AccountTypeChoice.EXPENSE)
    is_memo = serializers.BooleanField(default=False)
    is_active = serializers.BooleanField(default=True)


def serialize_general_entries(bu: BusinessUnit, cfg: BusinessUnitConfig, user) -> dict:
    from datetime import date

    is_admin = is_bua_admin(user)
    archive_source = getattr(bu, "archive_source_config", None)
    payment_warnings = evaluate_payment_drive(cfg.payment_drive_path) if is_admin else []
    calendar_override = bool(cfg.financial_calendar_id and cfg.financial_calendar.is_active)

    return {
        "pivot_currency": cfg.pivot_currency,
        "v2_post_rule": cfg.v2_post_rule,
        "v3_value_type": cfg.v3_value_type,
        "data_access_group_id": str(bu.data_access_group_id) if bu.data_access_group_id else None,
        "data_access_group_code": bu.data_access_group.code if bu.data_access_group_id else None,
        "primary_budget_ledger": cfg.primary_budget_ledger,
        "purchase_commitment_ledger": cfg.purchase_commitment_ledger,
        "expected_revenue_ledger": cfg.expected_revenue_ledger,
        "financial_calendar_id": str(cfg.financial_calendar_id) if cfg.financial_calendar_id else None,
        "financial_calendar_name": cfg.financial_calendar.name if cfg.financial_calendar_id else None,
        "max_periods": cfg.max_periods,
        "effective_max_periods": cfg.effective_max_periods,
        "calendar_override_active": calendar_override,
        "form_background_color": cfg.form_background_color,
        "allow_duplicate_coa_names": cfg.allow_duplicate_coa_names,
        "allow_duplicate_customer_names": cfg.allow_duplicate_customer_names,
        "allow_duplicate_supplier_names": cfg.allow_duplicate_supplier_names,
        "decimal_separator": cfg.decimal_separator,
        "thousand_separator": cfg.thousand_separator,
        "order_fulfilment_decimal_places": cfg.order_fulfilment_decimal_places,
        "date_format": cfg.date_format,
        "month_format": cfg.month_format,
        "date_separator": cfg.date_separator,
        "archive_to_bu_id": str(cfg.archive_to_bu_id) if cfg.archive_to_bu_id else None,
        "archive_to_bu_code": cfg.archive_to_bu.code if cfg.archive_to_bu_id else None,
        "archive_from_bu_id": str(archive_source.business_unit_id) if archive_source else None,
        "archive_from_bu_code": archive_source.business_unit.code if archive_source else None,
        "archive_designation": bu.archive_designation,
        "data_archived": cfg.data_archived,
        "payment_drive_path": cfg.payment_drive_path if is_admin else None,
        "payment_drive_restricted": not is_admin,
        "payment_drive_warnings": payment_warnings,
        "config_version": cfg.config_version,
        "previews": {
            "sample_number": format_bu_number("1234567.89123", cfg),
            "sample_date": format_bu_date(date(2026, 3, 5), cfg),
        },
    }


class DataAccessGroupCreateSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=150)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(default=True)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class DataAccessGroupUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class DataAccessGroupMemberInputSerializer(serializers.Serializer):
    user_id = serializers.UUIDField(required=False)
    email = serializers.EmailField(required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if not attrs.get("user_id") and not attrs.get("email"):
            raise serializers.ValidationError("Provide either 'user_id' or 'email'.")
        return attrs


class BusinessUnitAccessGrantInputSerializer(serializers.Serializer):
    data_access_group_id = serializers.UUIDField(required=False, allow_null=True)
    user_id = serializers.UUIDField(required=False)
    email = serializers.EmailField(required=False)
    read_only = serializers.BooleanField(default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class OperationLockAcquireSerializer(serializers.Serializer):
    operation_type = serializers.ChoiceField(choices=OperationLockType.choices)
    ttl_seconds = serializers.IntegerField(min_value=30, max_value=86400, default=900)
    session_key = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BUSSCControlSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["configure", "check"])
    ssc_active = serializers.BooleanField(required=False)
    simulate_reachable = serializers.BooleanField(default=True)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


def serialize_data_access_group(dag: DataAccessGroup) -> dict:
    memberships = dag.memberships.select_related("user").order_by("user__email")
    return {
        "id": str(dag.id),
        "domain_id": str(dag.domain_id),
        "code": dag.code,
        "name": dag.name,
        "description": dag.description,
        "is_active": dag.is_active,
        "business_unit_codes": list(dag.business_units.order_by("code").values_list("code", flat=True)),
        "members": [
            {
                "id": str(m.id),
                "user_id": str(m.user_id),
                "email": m.user.email,
                "full_name": m.user.full_name,
                "role": m.user.role,
            }
            for m in memberships
        ],
    }


def serialize_operation_lock(lock: BusinessUnitOperationLock) -> dict:
    return {
        "id": str(lock.id),
        "domain_id": str(lock.domain_id),
        "business_unit_id": str(lock.business_unit_id) if lock.business_unit_id else None,
        "business_unit_code": lock.business_unit.code if lock.business_unit_id else None,
        "operation_type": lock.operation_type,
        "operation_type_display": lock.get_operation_type_display(),
        "locked_by_email": lock.locked_by.email if lock.locked_by_id else "system",
        "acquired_at": lock.acquired_at.isoformat(),
        "expires_at": lock.expires_at.isoformat(),
        "released_at": lock.released_at.isoformat() if lock.released_at else None,
        "is_active": lock.is_active,
        "notes": lock.notes,
    }


def serialize_bu_data_access_context(bu: BusinessUnit) -> dict:
    from django.contrib.auth import get_user_model
    from .services_access import sweep_expired_operation_locks

    sweep_expired_operation_locks(domain=bu.domain)
    UserModel = get_user_model()
    dags = DataAccessGroup.objects.filter(domain=bu.domain).prefetch_related("memberships__user", "business_units")
    grants = bu.user_access_grants.select_related("user", "granted_by").order_by("user__email")
    org_users = (
        UserModel.objects.filter(organization_id=bu.domain.organization_id, is_active=True)
        .order_by("email")
    )
    active_locks = BusinessUnitOperationLock.objects.filter(business_unit=bu, is_active=True).select_related("locked_by")

    return {
        "assigned_data_access_group_id": str(bu.data_access_group_id) if bu.data_access_group_id else None,
        "assigned_data_access_group_code": bu.data_access_group.code if bu.data_access_group_id else None,
        "data_access_groups": [serialize_data_access_group(d) for d in dags],
        "direct_user_grants": [
            {
                "id": str(g.id),
                "user_id": str(g.user_id),
                "email": g.user.email,
                "full_name": g.user.full_name,
                "role": g.user.role,
                "read_only": g.read_only,
                "granted_by_email": g.granted_by.email if g.granted_by_id else None,
                "created_at": g.created_at.isoformat(),
            }
            for g in grants
        ],
        "organization_users": [
            {
                "id": str(u.id),
                "email": u.email,
                "full_name": u.full_name,
                "role": u.role,
            }
            for u in org_users
        ],
        "active_locks": [serialize_operation_lock(lk) for lk in active_locks],
    }


# ── Phase 6 Extension (Stage 1): BUN, Addresses & Group Rename Serializers ───


class PaymentTermsGroupSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentTermsGroup
        fields = ["id", "domain_id", "code", "name", "net_days", "description", "is_active"]


class PaymentTermsGroupInputSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=150)
    net_days = serializers.IntegerField(min_value=0, max_value=3650, default=30)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(default=True)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class PaymentMethodSerializer(serializers.ModelSerializer):
    direction_display = serializers.CharField(source="get_direction_display", read_only=True)

    class Meta:
        model = PaymentMethod
        fields = [
            "id",
            "domain_id",
            "code",
            "name",
            "direction",
            "direction_display",
            "description",
            "is_active",
        ]


class PaymentMethodInputSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=150)
    direction = serializers.ChoiceField(choices=PaymentMethodDirection.choices, default=PaymentMethodDirection.BOTH)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(default=True)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class AddressRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = AddressRecord
        fields = [
            "id",
            "domain_id",
            "address_code",
            "description",
            "contact_name",
            "line_1",
            "line_2",
            "line_3",
            "city",
            "state_county",
            "postal_code",
            "country",
            "telephone",
            "alt_telephone",
            "email",
            "notes",
            "is_active",
            "created_at",
            "updated_at",
        ]


class AddressRecordInputSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    address_code = serializers.CharField(max_length=20)
    description = serializers.CharField(max_length=150)
    contact_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    line_1 = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    line_2 = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    line_3 = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    city = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    state_county = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    postal_code = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    country = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    telephone = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    alt_telephone = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    email = serializers.EmailField(max_length=254, required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(default=True)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BusinessUnitAddressLinkInputSerializer(serializers.Serializer):
    designation = serializers.ChoiceField(choices=AddressDesignation.choices)
    address_id = serializers.UUIDField(required=False, allow_null=True)
    address_code = serializers.CharField(max_length=20, required=False, allow_blank=True, allow_null=True)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BusinessUnitNameInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150, required=False)
    description = serializers.CharField(required=False, allow_blank=False)
    lookup_code = serializers.CharField(max_length=30, required=False, allow_blank=True)
    short_heading = serializers.CharField(max_length=30, required=False, allow_blank=True)
    payment_terms_group_id = serializers.UUIDField(required=False, allow_null=True)
    email = serializers.EmailField(max_length=254, required=False, allow_blank=True)
    invoice_address_id = serializers.UUIDField(required=False, allow_null=True)
    invoice_address_code = serializers.CharField(max_length=20, required=False, allow_blank=True, allow_null=True)
    web_url = serializers.URLField(max_length=255, required=False, allow_blank=True)
    preferred_payment_method_id = serializers.UUIDField(required=False, allow_null=True)
    payment_receipt_method_id = serializers.UUIDField(required=False, allow_null=True)


class BusinessUnitNameAndAddressesPayloadSerializer(serializers.Serializer):
    bun = BusinessUnitNameInputSerializer(required=False)
    address_links = BusinessUnitAddressLinkInputSerializer(many=True, required=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BusinessUnitGroupRenameSerializer(serializers.Serializer):
    new_name = serializers.CharField(max_length=150)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


def serialize_bu_name_and_addresses(bu: BusinessUnit) -> dict:
    from .services_identity import get_or_create_bu_name_config

    bun = get_or_create_bu_name_config(bu)
    links = (
        BusinessUnitAddressLink.objects.filter(business_unit=bu)
        .select_related("address")
        .order_by("designation")
    )
    return {
        "business_unit_id": str(bu.id),
        "business_unit_code": bu.code,
        "name": bu.name,
        "description": bu.description or bu.name,
        "lookup_code": bun.lookup_code,
        "short_heading": bun.short_heading,
        "payment_terms_group_id": str(bun.payment_terms_group_id) if bun.payment_terms_group_id else None,
        "payment_terms_group_code": bun.payment_terms_group.code if bun.payment_terms_group_id else None,
        "payment_terms_group_name": bun.payment_terms_group.name if bun.payment_terms_group_id else None,
        "payment_terms_informational_note": (
            "Informational at the Business Unit level; does not automatically override "
            "payment terms on Customer, Supplier, or Transaction records."
        ),
        "email": bun.email,
        "invoice_address_id": str(bun.invoice_address_id) if bun.invoice_address_id else None,
        "invoice_address_code": bun.invoice_address.address_code if bun.invoice_address_id else None,
        "invoice_address": AddressRecordSerializer(bun.invoice_address).data if bun.invoice_address_id else None,
        "web_url": bun.web_url,
        "preferred_payment_method_id": (
            str(bun.preferred_payment_method_id) if bun.preferred_payment_method_id else None
        ),
        "preferred_payment_method_code": (
            bun.preferred_payment_method.code if bun.preferred_payment_method_id else None
        ),
        "payment_receipt_method_id": (
            str(bun.payment_receipt_method_id) if bun.payment_receipt_method_id else None
        ),
        "payment_receipt_method_code": (
            bun.payment_receipt_method.code if bun.payment_receipt_method_id else None
        ),
        "address_links": [
            {
                "id": str(lnk.id),
                "designation": lnk.designation,
                "designation_display": lnk.get_designation_display(),
                "address_id": str(lnk.address_id),
                "address_code": lnk.address.address_code,
                "address": AddressRecordSerializer(lnk.address).data,
                "notes": lnk.notes,
            }
            for lnk in links
        ],
    }


# ── Phase 6 Extension (Stage 2): Move, Status Lifecycle, Jobs & Preferences ──


class MoveBusinessUnitValidateSerializer(serializers.Serializer):
    destination_group_id = serializers.UUIDField(required=False, allow_null=True)


class MoveBusinessUnitSerializer(serializers.Serializer):
    destination_group_id = serializers.UUIDField()
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class TakeOfflineSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=["auto", "drain"], default="auto")
    force_disconnect = serializers.BooleanField(default=False)
    suspend_integrations = serializers.BooleanField(default=True)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class PutOnlineSerializer(serializers.Serializer):
    business_unit_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        allow_empty=True,
    )
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class OperatorDefaultBUSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    default_business_unit_id = serializers.UUIDField(required=False, allow_null=True)


class BUAOperationJobSerializer(serializers.ModelSerializer):
    operation_type_display = serializers.CharField(source="get_operation_type_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    requested_by_email = serializers.SerializerMethodField()

    class Meta:
        model = BUAOperationJob
        fields = [
            "id",
            "operation_type",
            "operation_type_display",
            "organization_id",
            "domain_id",
            "group_id",
            "business_unit_id",
            "entity_type_snapshot",
            "entity_code_snapshot",
            "entity_name_snapshot",
            "status",
            "status_display",
            "stage",
            "progress_percent",
            "records_total",
            "records_processed",
            "records_succeeded",
            "records_excluded",
            "records_failed",
            "warnings_json",
            "result_summary_json",
            "error_details",
            "comment",
            "requested_by_email",
            "started_at",
            "completed_at",
            "created_at",
        ]

    def get_requested_by_email(self, obj) -> str:
        return obj.requested_by.email if obj.requested_by_id else "system"


# ── Stage 3: Business Unit Synchronization Serializers ───────────────────────


class SyncAnalyzeSerializer(serializers.Serializer):
    entity_type = serializers.ChoiceField(choices=["BUSINESS_UNIT", "GROUP"])
    entity_id = serializers.UUIDField()
    target_mode = serializers.ChoiceField(
        choices=SyncTargetMode.choices,
        required=False,
        default=SyncTargetMode.DOMAIN,
    )
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class SyncResolveItemSerializer(serializers.Serializer):
    resolution = serializers.ChoiceField(choices=SyncResolutionChoice.choices)
    mapped_target_code = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    new_target_code = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class SyncBulkResolveSerializer(serializers.Serializer):
    item_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list,
    )
    filters = serializers.DictField(required=False, default=dict)
    resolution = serializers.ChoiceField(choices=SyncResolutionChoice.choices)
    mapped_target_code = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    dry_run = serializers.BooleanField(required=False, default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class SyncExecuteSerializer(serializers.Serializer):
    preview_only = serializers.BooleanField(required=False, default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


def serialize_sync_summary(s: SyncObjectSummary) -> dict:
    return {
        "id": str(s.id),
        "object_type": s.object_type,
        "object_label": s.object_label,
        "total": s.total_count,
        "reserved": s.reserved_count,
        "ignored": s.ignored_count,
        "created_using_source": s.created_using_source_count,
        "map_to_existing": s.map_to_existing_count,
        "mapped_to_new_name": s.mapped_to_new_name_count,
        "target_used": s.target_used_count,
        "target_overwritten": s.target_overwritten_count,
        "target_refreshed": s.target_refreshed_count,
        "unresolved": s.unresolved_count,
        "validation_result": s.validation_result,
        "validation_result_display": s.get_validation_result_display(),
        "validation_notes": s.validation_notes,
    }


def serialize_sync_conflict(c: SyncConflictItem) -> dict:
    return {
        "id": str(c.id),
        "sync_job_id": str(c.sync_job_id),
        "business_unit_id": str(c.business_unit_id) if c.business_unit_id else None,
        "business_unit_code": c.business_unit_code,
        "object_type": c.object_type,
        "object_label": c.object_label,
        "record_code": c.record_code,
        "parent_record_code": c.parent_record_code,
        "is_mandatory": c.is_mandatory,
        "is_reserved": c.is_reserved,
        "referenced_by_mandatory": c.referenced_by_mandatory,
        "exists_in_target": c.exists_in_target,
        "source_payload": c.source_payload,
        "target_payload": c.target_payload,
        "diff_fields": c.diff_fields,
        "children_preview": c.children_preview,
        "available_target_codes": c.available_target_codes,
        "proposed_resolution": c.proposed_resolution,
        "resolution": c.resolution,
        "resolution_display": c.get_resolution_display(),
        "mapped_target_code": c.mapped_target_code,
        "new_target_code": c.new_target_code,
        "validation_result": c.validation_result,
        "validation_result_display": c.get_validation_result_display(),
        "validation_message": c.validation_message,
        "resolved_by_email": c.resolved_by.email if c.resolved_by_id else None,
        "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
        "applied_at": c.applied_at.isoformat() if c.applied_at else None,
    }


def serialize_sync_job(job: SyncJob) -> dict:
    summaries = [serialize_sync_summary(s) for s in job.object_summaries.all()]
    any_failed = any(s["validation_result"] == SyncObjectResult.FAILED for s in summaries)
    total_unresolved = sum(s["unresolved"] for s in summaries)
    total_conflicts = job.conflict_items.count()
    entity_code = (
        job.source_bu.code
        if job.source_bu_id
        else (job.source_group.code if job.source_group_id else job.domain.code)
    )
    entity_name = (
        job.source_bu.name
        if job.source_bu_id
        else (job.source_group.name if job.source_group_id else job.domain.name)
    )
    return {
        "id": str(job.id),
        "operation_job": BUAOperationJobSerializer(job.operation_job).data,
        "domain_id": str(job.domain_id),
        "domain_name": job.domain.name,
        "entity_type": job.entity_type,
        "entity_code": entity_code,
        "entity_name": entity_name,
        "source_group_id": str(job.source_group_id) if job.source_group_id else None,
        "source_bu_id": str(job.source_bu_id) if job.source_bu_id else None,
        "target_mode": job.target_mode,
        "target_mode_display": job.get_target_mode_display(),
        "sync_status": job.sync_status,
        "sync_status_display": job.get_sync_status_display(),
        "is_group_batch": job.is_group_batch,
        "unit_results": job.unit_results_json,
        "object_summaries": summaries,
        "total_conflicts": total_conflicts,
        "unresolved_count": total_unresolved,
        "any_failed": any_failed,
        "can_execute": (
            job.sync_status == "READY_FOR_SYNCHRONIZATION"
            and total_unresolved == 0
            and not any_failed
        ),
        "validation_summary": job.validation_summary_json,
        "completion_report": job.completion_report_json,
        "created_by_email": job.created_by.email if job.created_by_id else None,
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }


# ── Stage 4: Business Unit Archiving Serializers ─────────────────────────────


class ArchiveExecuteSerializer(serializers.Serializer):
    is_delete_only = serializers.BooleanField(required=False, default=False)
    confirm_delete_only = serializers.BooleanField(required=False, default=False)
    confirm_bu_code = serializers.CharField(max_length=10, required=False, allow_blank=True, default="")
    ledger_archive = serializers.BooleanField(required=False, default=False)
    archive_period = serializers.IntegerField(min_value=1, max_value=999, required=False, allow_null=True, default=None)
    order_fulfilment_archive = serializers.BooleanField(required=False, default=False)
    archive_cutoff_date = serializers.DateField(required=False, allow_null=True, default=None)
    switch_off_detail_auditing = serializers.BooleanField(required=False, default=False)
    generate_failure_reasons = serializers.BooleanField(required=False, default=True)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    execute_inline = serializers.BooleanField(required=False, default=False)


def serialize_archive_failure_reason(r: ArchiveFailureReason) -> dict:
    return {
        "id": str(r.id),
        "archive_job_id": str(r.archive_job_id),
        "archive_code": r.archive_code,
        "business_unit_code": r.business_unit_code,
        "transaction_type": r.transaction_type,
        "transaction_id": r.transaction_id,
        "transaction_reference": r.transaction_reference,
        "failure_reason": r.failure_reason,
        "is_active_latest": r.is_active_latest,
        "created_at": r.created_at.isoformat(),
    }


def serialize_archive_job(job: ArchiveJob) -> dict:
    totals = job.totals_by_category or {}
    return {
        "id": str(job.id),
        "operation_job": BUAOperationJobSerializer(job.operation_job).data,
        "domain_id": str(job.domain_id),
        "live_bu_id": str(job.live_bu_id) if job.live_bu_id else None,
        "archive_bu_id": str(job.archive_bu_id) if job.archive_bu_id else None,
        "live_bu_code": job.live_bu_code,
        "archive_bu_code": job.archive_bu_code,
        "archive_code": job.archive_code,
        "is_delete_only": job.is_delete_only,
        "ledger_archive_requested": job.ledger_archive_requested,
        "archive_period": job.archive_period,
        "order_fulfilment_archive_requested": job.order_fulfilment_archive_requested,
        "archive_cutoff_date": job.archive_cutoff_date.isoformat() if job.archive_cutoff_date else None,
        "switch_off_detail_auditing": job.switch_off_detail_auditing,
        "audit_restored_verified": job.audit_restored_verified,
        "generate_failure_reasons": job.generate_failure_reasons,
        "totals_by_category": totals,
        "ledger_total": totals.get("ledger"),
        "sales_order_total": totals.get("sales_order"),
        "purchase_order_total": totals.get("purchase_order"),
        "movement_order_total": totals.get("movement_order"),
        "business_line_import_total": totals.get("business_line_import"),
        "picking_list_total": totals.get("picking_list"),
        "purchase_invoice_total": totals.get("purchase_invoice"),
        "purchase_requisition_total": totals.get("purchase_requisition"),
        "receipt_total": totals.get("receipt"),
        "receipt_note_total": totals.get("receipt_note"),
        "sales_invoice_total": totals.get("sales_invoice"),
        "failure_count": job.failure_reasons.count(),
        "comment": job.comment,
        "requested_by_email": job.requested_by.email if job.requested_by_id else "system",
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "created_at": job.created_at.isoformat(),
    }


# ── Stage 5: Packing & Store-to-Live Conversion Serializers ──────────────────


class PackRequestSerializer(serializers.Serializer):
    source_group_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    source_bu_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list,
    )
    target_group_id = serializers.UUIDField()
    suppress_transactions = serializers.BooleanField(required=False, default=False)
    reporting_backup_set = serializers.BooleanField(required=False, default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    execute_inline = serializers.BooleanField(required=False, default=False)


class ConvertStoreToLiveSerializer(serializers.Serializer):
    confirm_convert = serializers.BooleanField(required=False, default=False)
    comment = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


def serialize_pack_manifest(m: PackManifest) -> dict:
    return {
        "id": str(m.id),
        "operation_job": BUAOperationJobSerializer(m.operation_job).data,
        "domain_id": str(m.domain_id),
        "source_group_id": str(m.source_group_id) if m.source_group_id else None,
        "source_bu_id": str(m.source_bu_id) if m.source_bu_id else None,
        "target_group_id": str(m.target_group_id) if m.target_group_id else None,
        "target_group_type": m.target_group_type,
        "target_group_type_display": m.get_target_group_type_display(),
        "pack_code": m.pack_code,
        "source_group_code": m.source_group_code,
        "source_bu_codes": m.source_bu_codes,
        "target_group_code": m.target_group_code,
        "packed_bu_ids": m.packed_bu_ids,
        "suppress_transactions": m.suppress_transactions,
        "reporting_backup_set": m.reporting_backup_set,
        "reporting_backup_snapshot": m.reporting_backup_snapshot,
        "domain_snapshot": m.domain_snapshot,
        "included_categories": m.included_categories,
        "excluded_categories": m.excluded_categories,
        "objects_copied": m.objects_copied,
        "objects_skipped": m.objects_skipped,
        "unit_results": m.unit_results_json,
        "schema_version": m.schema_version,
        "erp_version": m.erp_version,
        "comment": m.comment,
        "requested_by_email": m.requested_by.email if m.requested_by_id else "system",
        "created_at": m.created_at.isoformat(),
        "completed_at": m.completed_at.isoformat() if m.completed_at else None,
    }
