"""
bua/models.py

Foundational Business Unit Administration (BUA) models following Infor SunSystems
logical hierarchy with strict per-organization Domain isolation.

Hierarchy:
  ClientOrganization (1) <---> (1) Domain
    └── BusinessUnitGroup (LIVE | STORE | PACKED_STORE, max 100 BUs each)
          └── BusinessUnit (3-char code, non-numeric start, ZZZ reserved)
"""
from __future__ import annotations

import re
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

MAX_BUSINESS_UNITS_PER_GROUP = 100
RESERVED_BUSINESS_UNIT_CODES = frozenset({"ZZZ"})
BUSINESS_UNIT_CODE_REGEX = re.compile(r"^[A-Z][A-Z0-9]{2}$")


def normalize_bu_code(code: str) -> str:
    return (code or "").strip().upper()


def validate_bu_code(raw_code: str) -> str:
    """Validate and return normalized 3-character SunSystems-style Business Unit code."""
    code = normalize_bu_code(raw_code)
    if len(code) != 3:
        raise ValidationError("Business unit code must be exactly 3 characters.")
    if code[0].isdigit():
        raise ValidationError("The first character of a business unit code must not be numeric.")
    if not BUSINESS_UNIT_CODE_REGEX.match(code):
        raise ValidationError(
            "Business unit code must start with A-Z followed by two alphanumeric characters (A-Z, 0-9)."
        )
    if code in RESERVED_BUSINESS_UNIT_CODES:
        raise ValidationError("Business unit code 'ZZZ' is reserved and cannot be used.")
    return code


class GroupType(models.TextChoices):
    LIVE = "LIVE", "Live"
    STORE = "STORE", "Store"
    PACKED_STORE = "PACKED_STORE", "Packed Store"


class ConnectionStatus(models.TextChoices):
    ONLINE = "ONLINE", "Online"
    GOING_OFFLINE = "GOING_OFFLINE", "Going Offline"
    OFFLINE = "OFFLINE", "Offline"


class SetupStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    INCOMPLETE = "INCOMPLETE", "Incomplete"
    READY = "READY", "Ready"


class ArchiveDesignation(models.TextChoices):
    LIVE = "LIVE", "Live Business Unit"
    ARCHIVE = "ARCHIVE", "Archive Business Unit"


class ConnectivityStatus(models.TextChoices):
    NOT_CONFIGURED = "NOT_CONFIGURED", "Not Configured"
    CONFIGURED_DISCONNECTED = "CONFIGURED_DISCONNECTED", "Configured (Not Connected)"
    CONNECTED = "CONNECTED", "Connected"
    ERROR = "ERROR", "Connectivity Error"


class SessionScope(models.TextChoices):
    BUA = "BUA", "Business Unit Administration"
    BUSINESS_UNIT = "BUSINESS_UNIT", "Business Unit"


class AuditEntityType(models.TextChoices):
    DOMAIN = "DOMAIN", "Domain"
    GROUP = "GROUP", "Business Unit Group"
    BUSINESS_UNIT = "BUSINESS_UNIT", "Business Unit"
    BUSINESS_UNIT_NAME = "BUSINESS_UNIT_NAME", "Business Unit Name"
    ADDRESS = "ADDRESS", "Address Record"
    PAYMENT_TERMS = "PAYMENT_TERMS", "Payment Terms Group"
    PAYMENT_METHOD = "PAYMENT_METHOD", "Payment Method"
    DATA_ACCESS = "DATA_ACCESS", "Data Access"
    SESSION = "SESSION", "Operator Session"
    OPERATION_LOCK = "OPERATION_LOCK", "Operation Lock"
    OPERATION_JOB = "OPERATION_JOB", "Operation Job"
    OPERATOR_PREFERENCE = "OPERATOR_PREFERENCE", "Operator Preference"
    SSC = "SSC", "SSC Control"
    SYNCHRONIZATION = "SYNCHRONIZATION", "Synchronization"
    ARCHIVE = "ARCHIVE", "Business Unit Archive"
    PACK = "PACK", "Business Unit Pack"
    CONVERT_GROUP = "CONVERT_GROUP", "Convert Store Group to Live"
    LANGUAGE = "LANGUAGE", "Base Language"
    MAINTENANCE = "MAINTENANCE", "Advanced Maintenance"
    LEDGER_BOOK = "LEDGER_BOOK", "Ledger Book"
    BUDGET_LABEL = "BUDGET_LABEL", "Budget Label"
    LEDGER_SETUP = "LEDGER_SETUP", "Ledger Setup"
    REPORT_MODEL = "REPORT_MODEL", "Report Model"
    FILTER_DICTIONARY = "FILTER_DICTIONARY", "Filter Data Dictionary"


class OperationLockType(models.TextChoices):
    BACKUP = "BACKUP", "Backup"
    RESTORE = "RESTORE", "Restore"
    ARCHIVE = "ARCHIVE", "Archive"
    COPY = "COPY", "Copy"
    MOVE = "MOVE", "Move"
    DELETE = "DELETE", "Delete"
    PACK = "PACK", "Pack"
    SYNCHRONIZE = "SYNCHRONIZE", "Synchronize"
    SETUP_MIGRATION = "SETUP_MIGRATION", "Setup Migration"
    STATUS_DRAIN = "STATUS_DRAIN", "Status Drain"
    INTEGRITY_CHECK = "INTEGRITY_CHECK", "Referential Integrity Check"
    BASE_LANGUAGE = "BASE_LANGUAGE", "Base Language Update"
    HOUSEKEEPING = "HOUSEKEEPING", "Housekeeping"
    CONSTRAINTS = "CONSTRAINTS", "Trusted Constraints"
    WORK_TABLES = "WORK_TABLES", "Clear Work Tables"
    FOREIGN_KEYS = "FOREIGN_KEYS", "Recreate Foreign Keys"


class AuditResult(models.TextChoices):
    SUCCESS = "SUCCESS", "Success"
    FAILURE = "FAILURE", "Failure"
    BLOCKED = "BLOCKED", "Blocked"


class Domain(models.Model):
    """Central shared reference-data environment for a single ClientOrganization."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.OneToOneField(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="bua_domain",
    )
    code = models.CharField(max_length=16, default="DOMAIN")
    name = models.CharField(max_length=150)
    connection_status = models.CharField(
        max_length=20,
        choices=ConnectionStatus.choices,
        default=ConnectionStatus.ONLINE,
    )
    sync_required = models.BooleanField(default=False)
    sync_reason = models.CharField(max_length=255, blank=True)

    # SSC integration flag separated from runtime connectivity
    ssc_active = models.BooleanField(default=False)
    ssc_connectivity_status = models.CharField(
        max_length=32,
        choices=ConnectivityStatus.choices,
        default=ConnectivityStatus.NOT_CONFIGURED,
    )
    ssc_last_checked_at = models.DateTimeField(null=True, blank=True)

    language_code = models.CharField(max_length=16, default="en-GB")
    language_description = models.CharField(max_length=80, default="English")

    # Latest action summary for fast dashboard rendering
    last_action_code = models.CharField(max_length=40, blank=True, default="PROVISION")
    last_action_at = models.DateTimeField(null=True, blank=True)
    last_action_comment = models.CharField(max_length=255, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["organization"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.organization.code})"

    def clean(self):
        self.code = (self.code or "DOMAIN").strip().upper()
        if not self.name and self.organization_id:
            self.name = f"{self.organization.name} Domain"
        if not self.ssc_active:
            self.ssc_connectivity_status = ConnectivityStatus.NOT_CONFIGURED
        elif self.ssc_connectivity_status == ConnectivityStatus.NOT_CONFIGURED:
            self.ssc_connectivity_status = ConnectivityStatus.CONFIGURED_DISCONNECTED

    def save(self, *args, **kwargs):
        self.clean()
        if self.last_action_at is None:
            self.last_action_at = timezone.now()
        super().save(*args, **kwargs)

    def build_snapshot(self) -> dict:
        """Capture Domain reference snapshot for Packed Store groups & synchronization."""
        return {
            "domain_id": str(self.id),
            "domain_code": self.code,
            "domain_name": self.name,
            "organization_id": str(self.organization_id),
            "organization_code": self.organization.code,
            "language_code": self.language_code,
            "language_description": self.language_description,
            "captured_at": timezone.now().isoformat(),
            "currency_codes": [
                {
                    "code": c.code,
                    "name": c.name,
                    "decimal_places": c.decimal_places,
                    "is_active": c.is_active,
                }
                for c in self.currency_codes.all().order_by("code")
            ],
            "financial_calendars": [
                {
                    "code": fc.code,
                    "name": fc.name,
                    "fiscal_year": fc.fiscal_year,
                    "period_count": fc.period_count,
                    "is_active": fc.is_active,
                }
                for fc in self.financial_calendars.all().order_by("-fiscal_year", "code")
            ],
            "data_access_groups": [
                {
                    "code": dag.code,
                    "name": dag.name,
                    "description": dag.description,
                    "is_active": dag.is_active,
                }
                for dag in self.data_access_groups.all().order_by("code")
            ],
            "payment_terms_groups": [
                {
                    "code": ptg.code,
                    "name": ptg.name,
                    "description": ptg.description,
                    "is_active": ptg.is_active,
                }
                for ptg in self.payment_terms_groups.all().order_by("code")
            ],
            "payment_methods": [
                {
                    "code": pm.code,
                    "name": pm.name,
                    "direction": pm.direction,
                    "is_active": pm.is_active,
                }
                for pm in self.payment_methods.all().order_by("code")
            ],
            "addresses": [
                {
                    "code": addr.address_code,
                    "address_code": addr.address_code,
                    "description": addr.description,
                    "city": addr.city,
                    "country": addr.country,
                    "email": addr.email,
                    "is_active": addr.is_active,
                }
                for addr in self.addresses.all().order_by("address_code")[:200]
            ],
        }


class BusinessUnitGroup(models.Model):
    """Logical grouping of up to 100 Business Units inside an organization's Domain."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="groups",
    )
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=150)
    group_type = models.CharField(
        max_length=20,
        choices=GroupType.choices,
        default=GroupType.LIVE,
    )
    connection_status = models.CharField(
        max_length=20,
        choices=ConnectionStatus.choices,
        default=ConnectionStatus.ONLINE,
    )
    sync_required = models.BooleanField(default=False)
    sync_reason = models.CharField(max_length=255, blank=True)

    # Packed Store foundation: preserves domain snapshot metadata
    domain_snapshot = models.JSONField(default=dict, blank=True)
    snapshot_captured_at = models.DateTimeField(null=True, blank=True)

    # SSC integration flag separated from runtime connectivity
    ssc_active = models.BooleanField(default=False)
    ssc_connectivity_status = models.CharField(
        max_length=32,
        choices=ConnectivityStatus.choices,
        default=ConnectivityStatus.NOT_CONFIGURED,
    )
    ssc_last_checked_at = models.DateTimeField(null=True, blank=True)

    language_code = models.CharField(max_length=16, default="en-GB")
    language_description = models.CharField(max_length=80, default="English")

    last_action_code = models.CharField(max_length=40, blank=True, default="CREATE")
    last_action_at = models.DateTimeField(null=True, blank=True)
    last_action_comment = models.CharField(max_length=255, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_bua_groups",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "code"],
                name="uq_bua_group_domain_code",
            ),
            models.UniqueConstraint(
                fields=["domain", "name"],
                name="uq_bua_group_domain_name",
            ),
        ]
        indexes = [
            models.Index(fields=["domain", "name"]),
            models.Index(fields=["domain", "group_type"]),
            models.Index(fields=["domain", "connection_status"]),
        ]

    def __str__(self):
        return f"{self.name} [{self.get_group_type_display()}]"

    def clean(self):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        if not self.code:
            raise ValidationError({"code": "Group code is required."})
        if not self.name:
            raise ValidationError({"name": "Group name is required."})
        if not self.ssc_active:
            self.ssc_connectivity_status = ConnectivityStatus.NOT_CONFIGURED
        elif self.ssc_connectivity_status == ConnectivityStatus.NOT_CONFIGURED:
            self.ssc_connectivity_status = ConnectivityStatus.CONFIGURED_DISCONNECTED

    def save(self, *args, **kwargs):
        self.clean()
        if self.last_action_at is None:
            self.last_action_at = timezone.now()
        super().save(*args, **kwargs)


class DataAccessGroup(models.Model):
    """Domain-scoped access control group restricting access to assigned Business Units."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="data_access_groups",
    )
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through="DataAccessGroupMember",
        through_fields=("data_access_group", "user"),
        related_name="bua_data_access_groups",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "code"],
                name="uq_bua_dag_domain_code",
            ),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"

    def clean(self):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        if not self.code:
            raise ValidationError({"code": "Data Access Group code is required."})
        if not self.name:
            raise ValidationError({"name": "Data Access Group name is required."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class DataAccessGroupMember(models.Model):
    """Explicit membership linking a user to a Domain-scoped DataAccessGroup."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    data_access_group = models.ForeignKey(
        DataAccessGroup,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bua_dag_memberships",
    )
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="granted_bua_dag_memberships",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["data_access_group", "user"],
                name="uq_bua_dag_member",
            ),
        ]

    def clean(self):
        if (
            self.user_id
            and self.data_access_group_id
            and self.user.organization_id
            and self.user.organization_id != self.data_access_group.domain.organization_id
        ):
            raise ValidationError("Users can only belong to Data Access Groups in their own organization.")

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class BusinessUnit(models.Model):
    """Individual operating entity within a Business Unit Group and Domain."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="business_units",
    )
    group = models.ForeignKey(
        BusinessUnitGroup,
        on_delete=models.PROTECT,
        related_name="business_units",
    )
    code = models.CharField(max_length=3)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)

    # Mirrors group.group_type == GroupType.LIVE for DB-level partial unique constraint
    is_live_environment = models.BooleanField(default=True, editable=False)
    # Explicit Live vs Archive designation (kept distinct from Store / Packed Store)
    archive_designation = models.CharField(
        max_length=16,
        choices=ArchiveDesignation.choices,
        default=ArchiveDesignation.LIVE,
        db_index=True,
    )

    connection_status = models.CharField(
        max_length=20,
        choices=ConnectionStatus.choices,
        default=ConnectionStatus.OFFLINE,
    )
    setup_status = models.CharField(
        max_length=20,
        choices=SetupStatus.choices,
        default=SetupStatus.DRAFT,
    )
    sync_required = models.BooleanField(default=False)
    sync_reason = models.CharField(max_length=255, blank=True)

    # Protects against casual deletion when financial/operational records exist
    has_posted_transactions = models.BooleanField(default=False)

    # SSC integration flag separated from runtime connectivity
    ssc_active = models.BooleanField(default=False)
    ssc_connectivity_status = models.CharField(
        max_length=32,
        choices=ConnectivityStatus.choices,
        default=ConnectivityStatus.NOT_CONFIGURED,
    )
    ssc_last_checked_at = models.DateTimeField(null=True, blank=True)

    data_access_group = models.ForeignKey(
        DataAccessGroup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="business_units",
    )

    language_code = models.CharField(max_length=16, default="en-GB")
    language_description = models.CharField(max_length=80, default="English")

    # Controlled Copy lineage & configuration/data separation metadata
    copied_from = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="copied_units",
    )
    copy_metadata = models.JSONField(default=dict, blank=True)

    last_action_code = models.CharField(max_length=40, blank=True, default="CREATE")
    last_action_at = models.DateTimeField(null=True, blank=True)
    last_action_comment = models.CharField(max_length=255, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_business_units",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code", "name"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(code="ZZZ") & ~Q(code=""),
                name="chk_bua_bu_code_not_zzz",
            ),
            # Live BUs must be unique across the organization's Domain;
            # Store / Packed Store BUs may mirror Live BU codes.
            models.UniqueConstraint(
                fields=["domain", "code"],
                condition=Q(is_live_environment=True),
                name="uq_bua_live_domain_bu_code",
            ),
            models.UniqueConstraint(
                fields=["group", "code"],
                name="uq_bua_group_bu_code",
            ),
        ]
        indexes = [
            models.Index(fields=["domain", "group", "code"]),
            models.Index(fields=["domain", "connection_status"]),
            models.Index(fields=["domain", "sync_required"]),
            models.Index(fields=["domain", "is_live_environment"]),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"

    def clean(self):
        self.code = validate_bu_code(self.code)
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "Business unit name is required."})

        if self.group_id:
            if not self.domain_id:
                self.domain_id = self.group.domain_id
            elif self.domain_id != self.group.domain_id:
                raise ValidationError(
                    {"group": "Business unit group must belong to the same Domain and organization."}
                )
            self.is_live_environment = self.group.group_type == GroupType.LIVE

        if self.data_access_group_id and self.domain_id:
            if self.data_access_group.domain_id != self.domain_id:
                raise ValidationError(
                    {"data_access_group": "Data access group must belong to the same Domain."}
                )

        if not self.ssc_active:
            self.ssc_connectivity_status = ConnectivityStatus.NOT_CONFIGURED
        elif self.ssc_connectivity_status == ConnectivityStatus.NOT_CONFIGURED:
            self.ssc_connectivity_status = ConnectivityStatus.CONFIGURED_DISCONNECTED

    def save(self, *args, **kwargs):
        self.clean()
        if self.last_action_at is None:
            self.last_action_at = timezone.now()

        with transaction.atomic():
            # Lock parent group to serialize concurrent creations/moves and enforce 100-unit limit
            locked_group = BusinessUnitGroup.objects.select_for_update().get(pk=self.group_id)
            self.domain_id = locked_group.domain_id
            self.is_live_environment = locked_group.group_type == GroupType.LIVE

            existing_count = (
                BusinessUnit.objects.filter(group_id=locked_group.id)
                .exclude(pk=self.pk)
                .count()
            )
            if existing_count >= MAX_BUSINESS_UNITS_PER_GROUP:
                raise ValidationError(
                    {
                        "group": (
                            f"Business unit group '{locked_group.name}' has reached the maximum "
                            f"limit of {MAX_BUSINESS_UNITS_PER_GROUP} business units."
                        )
                    }
                )
            super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.has_posted_transactions:
            raise ValidationError(
                "Cannot delete a business unit containing financial or operational records. "
                "Use controlled lifecycle or archiving instead."
            )
        from ledger.models import (
            BudgetLabel,
            BusinessUnitReportModel,
            FilterDictionaryState,
            LedgerBook,
            LedgerJournal,
            LedgerSetup,
            LedgerTransaction,
        )

        if LedgerTransaction.objects.filter(business_unit=self).exists() or LedgerJournal.objects.filter(business_unit=self).exists():
            raise ValidationError(
                "Cannot delete a business unit containing ledger journals or transactions."
            )
        BusinessUnitReportModel.objects.filter(business_unit=self).delete()
        FilterDictionaryState.objects.filter(business_unit=self).delete()
        BudgetLabel.objects.filter(business_unit=self).delete()
        LedgerSetup.objects.filter(business_unit=self).delete()
        LedgerBook.objects.filter(business_unit=self).delete()
        return super().delete(*args, **kwargs)


class BusinessUnitUserAccess(models.Model):
    """Explicit per-Business-Unit user authorization (for financial_user and auditor roles)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business_unit = models.ForeignKey(
        BusinessUnit,
        on_delete=models.CASCADE,
        related_name="user_access_grants",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bua_unit_access_grants",
    )
    read_only = models.BooleanField(default=False)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="granted_bua_unit_access",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business_unit", "user"],
                name="uq_bua_unit_user_access",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "business_unit"]),
        ]

    def clean(self):
        if (
            self.user_id
            and self.business_unit_id
            and self.user.organization_id
            and self.user.organization_id != self.business_unit.domain.organization_id
        ):
            raise ValidationError(
                "Cannot grant access to a business unit outside the user's organization."
            )

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class OperatorSession(models.Model):
    """Tracks live operator connections to BUA (Domain) and individual Business Units."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bua_sessions",
    )
    domain = models.ForeignKey(
        Domain,
        on_delete=models.CASCADE,
        related_name="sessions",
    )
    group = models.ForeignKey(
        BusinessUnitGroup,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="sessions",
    )
    business_unit = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="sessions",
    )
    session_scope = models.CharField(
        max_length=20,
        choices=SessionScope.choices,
        default=SessionScope.BUA,
    )
    session_key = models.CharField(max_length=64, db_index=True)
    started_at = models.DateTimeField(auto_now_add=True)
    last_heartbeat_at = models.DateTimeField(default=timezone.now, db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    end_reason = models.CharField(max_length=32, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["domain", "is_active", "last_heartbeat_at"]),
            models.Index(fields=["group", "is_active", "last_heartbeat_at"]),
            models.Index(fields=["business_unit", "is_active", "last_heartbeat_at"]),
            models.Index(fields=["user", "session_key", "is_active"]),
        ]

    def clean(self):
        if self.business_unit_id:
            self.session_scope = SessionScope.BUSINESS_UNIT
            self.group_id = self.business_unit.group_id
            self.domain_id = self.business_unit.domain_id
        else:
            self.session_scope = SessionScope.BUA
            self.group_id = None

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class BusinessUnitOperationLock(models.Model):
    """Exclusive administrative operation lock preventing concurrent conflicting jobs."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.CASCADE,
        related_name="operation_locks",
    )
    group = models.ForeignKey(
        BusinessUnitGroup,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="operation_locks",
    )
    business_unit = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="operation_locks",
    )
    operation_job_id = models.UUIDField(null=True, blank=True, db_index=True)
    operation_type = models.CharField(
        max_length=32,
        choices=OperationLockType.choices,
    )
    locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bua_operation_locks",
    )
    session_key = models.CharField(max_length=64, blank=True, default="")
    acquired_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    released_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    notes = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["-acquired_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business_unit"],
                condition=Q(is_active=True, business_unit__isnull=False),
                name="uq_bua_active_lock_per_bu",
            ),
            models.UniqueConstraint(
                fields=["group"],
                condition=Q(is_active=True, group__isnull=False),
                name="uq_bua_active_lock_per_group",
            ),
        ]
        indexes = [
            models.Index(fields=["domain", "is_active", "expires_at"]),
            models.Index(fields=["group", "is_active", "expires_at"]),
            models.Index(fields=["business_unit", "is_active", "expires_at"]),
        ]

    def __str__(self):
        target = self.business_unit.code if self.business_unit_id else self.domain.code
        return f"{self.operation_type} lock on {target} ({'active' if self.is_active else 'released'})"


class BUAAuditLog(models.Model):
    """Immutable audit log for all BUA administrative actions and security events."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bua_audit_logs",
    )
    domain = models.ForeignKey(
        Domain,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    entity_type = models.CharField(max_length=30, choices=AuditEntityType.choices)
    entity_id = models.CharField(max_length=64, db_index=True)
    entity_code = models.CharField(max_length=32, blank=True)
    action_code = models.CharField(max_length=40, db_index=True)
    action_description = models.CharField(max_length=255)
    operator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bua_audit_logs",
    )
    operator_email = models.CharField(max_length=254, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    previous_values = models.JSONField(default=dict, blank=True)
    new_values = models.JSONField(default=dict, blank=True)
    comment = models.TextField(blank=True)
    result = models.CharField(
        max_length=20,
        choices=AuditResult.choices,
        default=AuditResult.SUCCESS,
    )
    is_cross_organization = models.BooleanField(default=False)
    group_code_snapshot = models.CharField(max_length=32, blank=True, default="")
    target_group_code = models.CharField(max_length=32, blank=True, default="")
    target_bu_code = models.CharField(max_length=3, blank=True, default="")
    source_environment = models.CharField(max_length=80, blank=True, default="")
    target_environment = models.CharField(max_length=80, blank=True, default="")
    post_action_status = models.CharField(max_length=24, blank=True, default="")
    operation_job_id = models.UUIDField(null=True, blank=True, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)

    class Meta:
        ordering = ["-occurred_at"]
        default_permissions = ("view",)
        indexes = [
            models.Index(fields=["organization", "occurred_at"]),
            models.Index(fields=["domain", "occurred_at"]),
            models.Index(fields=["domain", "action_code", "occurred_at"]),
            models.Index(fields=["domain", "entity_code", "occurred_at"]),
            models.Index(fields=["domain", "target_bu_code", "occurred_at"]),
            models.Index(fields=["entity_type", "entity_id", "occurred_at"]),
        ]

    def __str__(self):
        return f"{self.occurred_at.isoformat()} | {self.action_code} | {self.entity_type}:{self.entity_code}"

    def save(self, *args, **kwargs):
        if self.pk and BUAAuditLog.objects.filter(pk=self.pk).exists():
            raise ValueError("BUA audit log entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("BUA audit log entries cannot be deleted.")


# ── Phase 3: Financial Calendar & Business Unit Setup Config ─────────────────

BUDGET_LEDGER_CODES = tuple("BCDEFGHIJK")
BUDGET_LEDGER_CHOICES = [("", "Not Assigned")] + [(c, f"Ledger {c}") for c in BUDGET_LEDGER_CODES]
HEX_COLOR_REGEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class DateFormatChoice(models.TextChoices):
    EUROPEAN = "EUROPEAN", "European (DD/MM/YYYY)"
    AMERICAN = "AMERICAN", "American (MM/DD/YYYY)"
    ORIENTAL = "ORIENTAL", "Oriental (YYYY/MM/DD)"


class MonthFormatChoice(models.TextChoices):
    NUMERICAL = "NUMERICAL", "Numerical"
    ALPHABETICAL = "ALPHABETICAL", "Alphabetical"


class V1PostRule(models.TextChoices):
    MUST_ENTER = "MUST_ENTER", "Must Be Entered"
    CALCULATED_IF_NOT_ENTERED = "CALCULATED_IF_NOT_ENTERED", "Calculated If Not Entered"


class V1BalancingMode(models.TextChoices):
    MANUAL = "MANUAL", "Manual"
    AUTOMATIC = "AUTOMATIC", "Automatic"


class V2PostRule(models.TextChoices):
    UNDEFINED = "UNDEFINED", "Undefined"
    ONLY_IF_ENTERED = "ONLY_IF_ENTERED", "Only Present If Entered"
    CALCULATED_IF_NOT_ENTERED = "CALCULATED_IF_NOT_ENTERED", "Calculated If Not Entered"


class V2BalancingMode(models.TextChoices):
    NONE = "NONE", "None"
    MANUAL = "MANUAL", "Manual"


class V3ValueType(models.TextChoices):
    NOT_DEFINED = "NOT_DEFINED", "Not Defined"
    SECOND_BASE = "SECOND_BASE", "Second Base Currency"
    REPORTING = "REPORTING", "Reporting Currency"


class V3PostRule(models.TextChoices):
    UNDEFINED = "UNDEFINED", "Undefined"
    ALWAYS_CALCULATED = "ALWAYS_CALCULATED", "Always Calculated"


class V3BalancingMode(models.TextChoices):
    NONE = "NONE", "None"
    AUTOMATIC = "AUTOMATIC", "Automatic"


class V4CurrencyMode(models.TextChoices):
    NOT_DEFINED = "NOT_DEFINED", "Not Defined"
    FIXED = "FIXED", "Fixed Currency"
    VARIABLE = "VARIABLE", "Variable Currency"


class V4PostRule(models.TextChoices):
    UNDEFINED = "UNDEFINED", "Undefined"
    ONLY_IF_ENTERED = "ONLY_IF_ENTERED", "Only Present If Entered"
    CALCULATED_IF_NOT_ENTERED = "CALCULATED_IF_NOT_ENTERED", "Calculated If Not Entered"
    ALWAYS_CALCULATED = "ALWAYS_CALCULATED", "Always Calculated"


class V4BalancingMode(models.TextChoices):
    NONE = "NONE", "None"
    MANUAL = "MANUAL", "Manual"
    AUTOMATIC = "AUTOMATIC", "Automatic"


class V5PostRule(models.TextChoices):
    UNDEFINED = "UNDEFINED", "Undefined"
    RATE_ONLY = "RATE_ONLY", "Rate Reference Only (No Amount)"


class MemoPostRule(models.TextChoices):
    UNDEFINED = "UNDEFINED", "Undefined"
    OPTIONAL = "OPTIONAL", "Optional Statistical Entry"
    REQUIRED_FOR_MEMO_ACCOUNTS = "REQUIRED_FOR_MEMO_ACCOUNTS", "Required on Memo Accounts"


class AccountTypeChoice(models.TextChoices):
    ASSET = "ASSET", "Asset"
    LIABILITY = "LIABILITY", "Liability"
    EQUITY = "EQUITY", "Equity"
    REVENUE = "REVENUE", "Revenue"
    EXPENSE = "EXPENSE", "Expense"
    MEMO = "MEMO", "Memo (Statistical)"


class CurrencyCode(models.Model):
    """Domain-scoped Currency Code definition."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="currency_codes",
    )
    code = models.CharField(max_length=3)
    name = models.CharField(max_length=100)
    decimal_places = models.PositiveSmallIntegerField(
        default=2,
        validators=[MinValueValidator(0), MaxValueValidator(3)],
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["domain", "code"], name="uq_bua_currency_domain_code"),
        ]

    def __str__(self):
        return f"{self.code} ({self.name})"

    def clean(self):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        if len(self.code) != 3 or not self.code.isalpha():
            raise ValidationError({"code": "Currency code must be a 3-letter ISO alphabetic code."})
        if not self.name:
            raise ValidationError({"name": "Currency name is required."})
        if not (0 <= int(self.decimal_places) <= 3):
            raise ValidationError({"decimal_places": "Currency decimal places must be between 0 and 3."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class CurrencyPeriodRate(models.Model):
    """Domain-scoped period exchange rate between two currencies."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="currency_period_rates",
    )
    from_currency = models.CharField(max_length=3)
    to_currency = models.CharField(max_length=3)
    fiscal_year = models.PositiveSmallIntegerField(default=2026)
    period_number = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(999)],
    )
    rate = models.DecimalField(max_digits=20, decimal_places=8)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fiscal_year", "-period_number", "from_currency", "to_currency"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "from_currency", "to_currency", "fiscal_year", "period_number"],
                name="uq_bua_period_rate",
            ),
        ]

    def clean(self):
        self.from_currency = (self.from_currency or "").strip().upper()
        self.to_currency = (self.to_currency or "").strip().upper()
        if len(self.from_currency) != 3 or len(self.to_currency) != 3:
            raise ValidationError("Currency codes must be 3 characters.")
        if self.rate is None or Decimal(self.rate) <= Decimal("0"):
            raise ValidationError({"rate": "Exchange rate must be greater than zero."})
        if self.from_currency == self.to_currency and Decimal(self.rate) != Decimal("1"):
            raise ValidationError({"rate": "Fixed currency conversion to itself must have a rate of 1."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class CurrencyDailyRate(models.Model):
    """Domain-scoped daily exchange rate between two currencies."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="currency_daily_rates",
    )
    from_currency = models.CharField(max_length=3)
    to_currency = models.CharField(max_length=3)
    effective_date = models.DateField()
    rate = models.DecimalField(max_digits=20, decimal_places=8)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_date", "from_currency", "to_currency"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "from_currency", "to_currency", "effective_date"],
                name="uq_bua_daily_rate",
            ),
        ]

    def clean(self):
        self.from_currency = (self.from_currency or "").strip().upper()
        self.to_currency = (self.to_currency or "").strip().upper()
        if len(self.from_currency) != 3 or len(self.to_currency) != 3:
            raise ValidationError("Currency codes must be 3 characters.")
        if self.rate is None or Decimal(self.rate) <= Decimal("0"):
            raise ValidationError({"rate": "Exchange rate must be greater than zero."})
        if self.from_currency == self.to_currency and Decimal(self.rate) != Decimal("1"):
            raise ValidationError({"rate": "Fixed currency conversion to itself must have a rate of 1."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class AccountReference(models.Model):
    """Lightweight Chart-of-Accounts reference for validating non-Memo balancing accounts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="account_references",
    )
    business_unit = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="account_references",
    )
    account_code = models.CharField(max_length=32)
    name = models.CharField(max_length=150)
    account_type = models.CharField(
        max_length=20,
        choices=AccountTypeChoice.choices,
        default=AccountTypeChoice.EXPENSE,
    )
    is_memo = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["account_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "business_unit", "account_code"],
                name="uq_bua_acct_ref_bu_code",
            ),
            models.UniqueConstraint(
                fields=["domain", "account_code"],
                condition=Q(business_unit__isnull=True),
                name="uq_bua_acct_ref_domain_code",
            ),
        ]

    def __str__(self):
        return f"{self.account_code} - {self.name}"

    def clean(self):
        self.account_code = (self.account_code or "").strip().upper()
        self.name = (self.name or "").strip()
        if self.account_type == AccountTypeChoice.MEMO:
            self.is_memo = True
        if self.business_unit_id and self.business_unit.domain_id != self.domain_id:
            raise ValidationError({"business_unit": "Account reference BU must belong to the same Domain."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


def validate_balancing_account(domain: Domain, bu: BusinessUnit, account_code: str, field_name: str) -> None:
    """Verify a balancing account exists for the BU/Domain, is active, and is NOT a Memo account."""
    code = (account_code or "").strip().upper()
    if not code:
        raise ValidationError({field_name: "Balancing account code is required."})
    acct = (
        AccountReference.objects.filter(
            domain=domain,
            account_code=code,
            is_active=True,
        )
        .filter(Q(business_unit=bu) | Q(business_unit__isnull=True))
        .order_by("-business_unit_id")
        .first()
    )
    if acct is None:
        raise ValidationError(
            {field_name: f"Balancing account '{code}' does not exist or is inactive in this Business Unit/Domain."}
        )
    if acct.is_memo or acct.account_type == AccountTypeChoice.MEMO:
        raise ValidationError(
            {field_name: f"Balancing account '{code}' is a Memo account and cannot be used for currency balancing."}
        )


def validate_single_non_numeric_char(value: str, field_label: str, *, allow_space: bool = True) -> str:
    if value is None or len(value) != 1:
        raise ValidationError(f"{field_label} must be a single character.")
    if value.isdigit():
        raise ValidationError(f"{field_label} cannot be a numeric digit.")
    if not allow_space and value == " ":
        raise ValidationError(f"{field_label} cannot be a space.")
    return value


def validate_pivot_rules(pivot_currency: int, v2_post_rule: str, v3_value_type: str) -> None:
    if pivot_currency not in (1, 2, 3):
        raise ValidationError(
            {"pivot_currency": "Pivot currency must be Value 1, Value 2, or Value 3 (Values 4 and 5 cannot be pivot)."}
        )
    if v3_value_type == "REPORTING" and pivot_currency == 3:
        raise ValidationError(
            {"pivot_currency": "Value 3 cannot be selected as pivot when configured as a Reporting Currency."}
        )
    if v3_value_type == "SECOND_BASE":
        if pivot_currency not in (1, 3):
            raise ValidationError(
                {
                    "pivot_currency": (
                        "When both Base Currency (Value 1) and Second Base Currency (Value 3) are defined, "
                        "the pivot currency must be Value 1 or Value 3."
                    )
                }
            )
    elif v2_post_rule != "UNDEFINED":
        if pivot_currency not in (1, 2):
            raise ValidationError(
                {
                    "pivot_currency": (
                        "When only Base Currency (Value 1) and Transaction Currency (Value 2) are defined, "
                        "the pivot currency must be Value 1 or Value 2."
                    )
                }
            )
    else:
        if pivot_currency != 1:
            raise ValidationError(
                {"pivot_currency": "Only Base Currency (Value 1) is defined, so pivot currency must be Value 1."}
            )


def evaluate_payment_drive(path: str) -> list[str]:
    """Validate payment drive path safety and return multi-server deployment warnings."""
    cleaned = (path or "").strip()
    if not cleaned:
        return []
    if "\x00" in cleaned or "\n" in cleaned or "\r" in cleaned:
        raise ValidationError({"payment_drive_path": "Payment drive path contains invalid control characters."})
    # Block path traversal segments
    normalized_parts = cleaned.replace("\\", "/").split("/")
    if ".." in normalized_parts:
        raise ValidationError({"payment_drive_path": "Path traversal ('..') is not permitted in Payment Drive."})

    unc_pattern = re.compile(r"^\\\\[^\\/:*?\"<>|\r\n]+\\[^\\/:*?\"<>|\r\n]+")
    drive_pattern = re.compile(r"^[A-Za-z]:\\")
    posix_pattern = re.compile(r"^/[A-Za-z0-9._/-]+")

    if not (unc_pattern.match(cleaned) or drive_pattern.match(cleaned) or posix_pattern.match(cleaned)):
        raise ValidationError(
            {
                "payment_drive_path": (
                    "Payment drive must be a valid UNC share (\\\\server\\share\\folder), "
                    "shared POSIX mount (/mnt/payments), or drive path (P:\\payments)."
                )
            }
        )

    warnings: list[str] = []
    lower = cleaned.lower()
    if lower.startswith("c:\\") or lower.startswith("/tmp") or lower.startswith("/home"):
        warnings.append(
            "Local host path detected. Multi-application-server deployments require shared network storage "
            "(UNC share or clustered POSIX mount) with read/write permissions for the ERP service account."
        )
    elif drive_pattern.match(cleaned):
        warnings.append(
            "Mapped drive letter detected. Ensure the same shared location is consistently mounted with "
            "read/write permissions across all application servers."
        )
    return warnings


class FinancialCalendar(models.Model):
    """Domain-scoped financial calendar governing accounting period counts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="financial_calendars",
    )
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=150)
    fiscal_year = models.PositiveSmallIntegerField(default=2026)
    fiscal_year_start_date = models.DateField(null=True, blank=True)
    period_count = models.PositiveSmallIntegerField(
        default=12,
        validators=[MinValueValidator(1), MaxValueValidator(999)],
    )
    current_open_period = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(999)],
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-fiscal_year", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "code"],
                name="uq_bua_calendar_domain_code",
            ),
        ]

    def __str__(self):
        return f"{self.code} - {self.name} ({self.period_count} periods)"

    def clean(self):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        if not self.code:
            raise ValidationError({"code": "Calendar code is required."})
        if not self.name:
            raise ValidationError({"name": "Calendar name is required."})
        if not (1 <= int(self.period_count) <= 999):
            raise ValidationError({"period_count": "Period count must be between 1 and 999."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class BusinessUnitConfig(models.Model):
    """Business Unit Setup configuration (Phase 3 General Entries + future Phase 4-6 fields)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business_unit = models.OneToOneField(
        BusinessUnit,
        on_delete=models.CASCADE,
        related_name="config",
    )

    # Pivot & Currency Configuration Context
    pivot_currency = models.PositiveSmallIntegerField(
        choices=[(1, "Value 1 (Base)"), (2, "Value 2 (Transaction)"), (3, "Value 3 (Second Base)")],
        default=1,
    )

    # Value 1 — Base Currency
    v1_name = models.CharField(max_length=80, default="Base Currency")
    v1_currency_code = models.CharField(max_length=3, blank=True, default="")
    v1_post_rule = models.CharField(
        max_length=32,
        choices=V1PostRule.choices,
        default=V1PostRule.MUST_ENTER,
    )
    v1_decimal_places = models.PositiveSmallIntegerField(
        default=2,
        validators=[MinValueValidator(0), MaxValueValidator(3)],
    )
    v1_balancing_mode = models.CharField(
        max_length=20,
        choices=V1BalancingMode.choices,
        default=V1BalancingMode.MANUAL,
    )
    v1_rounding_threshold = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    v1_credit_account_code = models.CharField(max_length=32, blank=True, default="")
    v1_debit_account_code = models.CharField(max_length=32, blank=True, default="")

    # Value 2 — Transaction Currency
    v2_name = models.CharField(max_length=80, default="Transaction Currency")
    v2_post_rule = models.CharField(
        max_length=32,
        choices=V2PostRule.choices,
        default=V2PostRule.ONLY_IF_ENTERED,
    )
    v2_balancing_mode = models.CharField(
        max_length=20,
        choices=V2BalancingMode.choices,
        default=V2BalancingMode.NONE,
    )
    v2_credit_account_code = models.CharField(max_length=32, blank=True, default="")
    v2_debit_account_code = models.CharField(max_length=32, blank=True, default="")

    # Value 3 — Second Base or Reporting Currency
    v3_value_type = models.CharField(
        max_length=32,
        choices=V3ValueType.choices,
        default=V3ValueType.NOT_DEFINED,
    )
    v3_name = models.CharField(max_length=80, default="Second Base / Reporting Currency")
    v3_currency_code = models.CharField(max_length=3, blank=True, default="")
    v3_post_rule = models.CharField(
        max_length=32,
        choices=V3PostRule.choices,
        default=V3PostRule.UNDEFINED,
    )
    v3_decimal_places = models.PositiveSmallIntegerField(
        default=2,
        validators=[MinValueValidator(0), MaxValueValidator(3)],
    )
    v3_balancing_mode = models.CharField(
        max_length=20,
        choices=V3BalancingMode.choices,
        default=V3BalancingMode.NONE,
    )
    v3_rounding_threshold = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    v3_credit_account_code = models.CharField(max_length=32, blank=True, default="")
    v3_debit_account_code = models.CharField(max_length=32, blank=True, default="")

    # Value 4 — Optional Fourth Currency (Fixed or Variable; disabled by default)
    v4_enabled = models.BooleanField(default=False)
    v4_name = models.CharField(max_length=80, default="Fourth Currency")
    v4_currency_mode = models.CharField(
        max_length=20,
        choices=V4CurrencyMode.choices,
        default=V4CurrencyMode.NOT_DEFINED,
    )
    v4_currency_code = models.CharField(max_length=3, blank=True, default="")
    v4_post_rule = models.CharField(
        max_length=32,
        choices=V4PostRule.choices,
        default=V4PostRule.UNDEFINED,
    )
    v4_decimal_places = models.PositiveSmallIntegerField(
        default=2,
        validators=[MinValueValidator(0), MaxValueValidator(3)],
    )
    v4_balancing_mode = models.CharField(
        max_length=20,
        choices=V4BalancingMode.choices,
        default=V4BalancingMode.NONE,
    )
    v4_rounding_threshold = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    v4_credit_account_code = models.CharField(max_length=32, blank=True, default="")
    v4_debit_account_code = models.CharField(max_length=32, blank=True, default="")

    # Value 5 — Optional Fifth Currency (Rate-Only Reference, no transaction amount; disabled by default)
    v5_enabled = models.BooleanField(default=False)
    v5_name = models.CharField(max_length=80, default="Fifth Currency (Rate Reference)")
    v5_currency_code = models.CharField(max_length=3, blank=True, default="")
    v5_rate_source_value = models.PositiveSmallIntegerField(
        choices=[(1, "Value 1 (Base)"), (2, "Value 2 (Transaction)"), (3, "Value 3 (Second Base)")],
        default=1,
    )
    v5_post_rule = models.CharField(
        max_length=32,
        choices=V5PostRule.choices,
        default=V5PostRule.UNDEFINED,
    )

    # Memo Value — Optional Statistical/Quantity Value (sign-preserving, non-balancing; disabled by default)
    memo_enabled = models.BooleanField(default=False)
    memo_name = models.CharField(max_length=80, default="Memo Value")
    memo_unit_label = models.CharField(max_length=24, blank=True, default="Units")
    memo_post_rule = models.CharField(
        max_length=32,
        choices=MemoPostRule.choices,
        default=MemoPostRule.UNDEFINED,
    )
    memo_decimal_places = models.PositiveSmallIntegerField(
        default=2,
        validators=[MinValueValidator(0), MaxValueValidator(3)],
    )

    # Options
    primary_budget_ledger = models.CharField(max_length=1, blank=True, choices=BUDGET_LEDGER_CHOICES, default="")
    purchase_commitment_ledger = models.CharField(max_length=1, blank=True, choices=BUDGET_LEDGER_CHOICES, default="")
    expected_revenue_ledger = models.CharField(max_length=1, blank=True, choices=BUDGET_LEDGER_CHOICES, default="")
    primary_budget_ledger_book = models.ForeignKey(
        "ledger.LedgerBook",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="primary_budget_for_configs",
    )
    purchase_commitment_ledger_book = models.ForeignKey(
        "ledger.LedgerBook",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="purchase_commitment_for_configs",
    )
    expected_revenue_ledger_book = models.ForeignKey(
        "ledger.LedgerBook",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="expected_revenue_for_configs",
    )
    financial_calendar = models.ForeignKey(
        FinancialCalendar,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="business_unit_configs",
    )
    max_periods = models.PositiveSmallIntegerField(
        default=12,
        validators=[MinValueValidator(1), MaxValueValidator(999)],
    )
    form_background_color = models.CharField(max_length=7, default="#FFFFFF")
    allow_duplicate_coa_names = models.BooleanField(default=False)
    allow_duplicate_customer_names = models.BooleanField(default=False)
    allow_duplicate_supplier_names = models.BooleanField(default=False)

    # Number & Order Fulfilment Formatting
    decimal_separator = models.CharField(max_length=1, default=".")
    thousand_separator = models.CharField(max_length=1, default=",")
    order_fulfilment_decimal_places = models.PositiveSmallIntegerField(
        default=2,
        validators=[MinValueValidator(0), MaxValueValidator(5)],
    )

    # Date Details
    date_format = models.CharField(
        max_length=20,
        choices=DateFormatChoice.choices,
        default=DateFormatChoice.EUROPEAN,
    )
    month_format = models.CharField(
        max_length=20,
        choices=MonthFormatChoice.choices,
        default=MonthFormatChoice.NUMERICAL,
    )
    date_separator = models.CharField(max_length=1, default="/")

    # Archiving (1-to-1 Live <-> Archive pairing; data_archived is system-controlled)
    archive_to_bu = models.OneToOneField(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="archive_source_config",
    )
    data_archived = models.BooleanField(default=False, editable=False)

    # Payment
    payment_drive_path = models.CharField(max_length=500, blank=True, default="")

    config_version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def effective_max_periods(self) -> int:
        if self.financial_calendar_id and self.financial_calendar.is_active:
            return self.financial_calendar.period_count
        return self.max_periods

    @property
    def archive_from_bu(self):
        return getattr(self.business_unit, "archive_source_config", None)

    def clean(self):
        validate_pivot_rules(self.pivot_currency, self.v2_post_rule, self.v3_value_type)

        # Budget ledger codes B-K and uniqueness against primary
        for field_name in ("primary_budget_ledger", "purchase_commitment_ledger", "expected_revenue_ledger"):
            val = (getattr(self, field_name) or "").strip().upper()
            if val and val not in BUDGET_LEDGER_CODES:
                raise ValidationError({field_name: "Budget ledger code must be between B and K."})
            setattr(self, field_name, val)

        if self.primary_budget_ledger:
            if self.purchase_commitment_ledger == self.primary_budget_ledger:
                raise ValidationError(
                    {"purchase_commitment_ledger": "Purchase Commitment Ledger must not match the Primary Budget Ledger."}
                )
            if self.expected_revenue_ledger == self.primary_budget_ledger:
                raise ValidationError(
                    {"expected_revenue_ledger": "Expected Revenue Ledger must not match the Primary Budget Ledger."}
                )

        if not (1 <= int(self.max_periods) <= 999):
            raise ValidationError({"max_periods": "Maximum number of periods must be between 1 and 999."})

        if self.financial_calendar_id and self.business_unit_id:
            if self.financial_calendar.domain_id != self.business_unit.domain_id:
                raise ValidationError({"financial_calendar": "Financial calendar must belong to the same Domain."})

        if not HEX_COLOR_REGEX.match(self.form_background_color or ""):
            raise ValidationError({"form_background_color": "Form background colour must be a valid hex code (e.g. #FFFFFF)."})

        # Separators (space allowed on thousand_separator)
        validate_single_non_numeric_char(self.decimal_separator, "Decimal Separator", allow_space=False)
        validate_single_non_numeric_char(self.thousand_separator, "Thousand Separator", allow_space=True)
        validate_single_non_numeric_char(self.date_separator, "Date Separator", allow_space=True)

        if self.decimal_separator == self.thousand_separator:
            raise ValidationError(
                {"thousand_separator": "Thousand separator must be different from the decimal separator."}
            )

        if not (0 <= int(self.order_fulfilment_decimal_places) <= 5):
            raise ValidationError(
                {"order_fulfilment_decimal_places": "Order fulfilment decimal places must be between 0 and 5."}
            )

        # Archiving 1-to-1 integrity
        if self.archive_to_bu_id and self.business_unit_id:
            if self.archive_to_bu_id == self.business_unit_id:
                raise ValidationError({"archive_to_bu": "A business unit cannot archive to itself."})
            if not self.business_unit.is_live_environment:
                raise ValidationError(
                    {"archive_to_bu": "Only Live business units can designate an Archive destination business unit."}
                )
            if self.business_unit.archive_designation == ArchiveDesignation.ARCHIVE:
                raise ValidationError(
                    {"archive_to_bu": "An Archive business unit cannot designate an outgoing Archive destination."}
                )
            if self.archive_to_bu.domain_id != self.business_unit.domain_id:
                raise ValidationError({"archive_to_bu": "Archive business unit must belong to the same Domain."})
            if hasattr(self.business_unit, "archive_source_config") and self.business_unit.archive_source_config_id != self.id:
                raise ValidationError(
                    {"archive_to_bu": "An Archive business unit cannot simultaneously archive to another unit."}
                )
            # Target cannot itself already archive to something else
            target_cfg = getattr(self.archive_to_bu, "config", None)
            if target_cfg and target_cfg.archive_to_bu_id:
                raise ValidationError(
                    {"archive_to_bu": "Selected Archive business unit already has an outgoing archive target."}
                )

        evaluate_payment_drive(self.payment_drive_path)
        self._clean_currency_values_1_to_3()
        self._clean_currency_values_4_to_memo()

    def _clean_currency_values_1_to_3(self):
        """Validate Value 1, Value 2, and Value 3 currency rules and balancing accounts."""
        self.v1_currency_code = (self.v1_currency_code or "").strip().upper()
        self.v3_currency_code = (self.v3_currency_code or "").strip().upper()
        for fld in (
            "v1_credit_account_code",
            "v1_debit_account_code",
            "v2_credit_account_code",
            "v2_debit_account_code",
            "v3_credit_account_code",
            "v3_debit_account_code",
        ):
            setattr(self, fld, (getattr(self, fld) or "").strip().upper())

        if self.v1_currency_code:
            if len(self.v1_currency_code) != 3 or not self.v1_currency_code.isalpha():
                raise ValidationError({"v1_currency_code": "Base currency code must be a 3-letter ISO code."})
            if self.business_unit_id:
                c1 = CurrencyCode.objects.filter(
                    domain_id=self.business_unit.domain_id,
                    code=self.v1_currency_code,
                    is_active=True,
                ).first()
                if c1 is None:
                    raise ValidationError(
                        {"v1_currency_code": f"Currency code '{self.v1_currency_code}' is not defined/active in this Domain."}
                    )
                if int(self.v1_decimal_places) > c1.decimal_places:
                    raise ValidationError(
                        {
                            "v1_decimal_places": (
                                f"Base currency decimal places ({self.v1_decimal_places}) cannot exceed "
                                f"{self.v1_currency_code} currency precision ({c1.decimal_places})."
                            )
                        }
                    )

        if not (0 <= int(self.v1_decimal_places) <= 3):
            raise ValidationError({"v1_decimal_places": "Base currency decimal places must be between 0 and 3."})

        if self.v1_balancing_mode == V1BalancingMode.AUTOMATIC:
            if not self.v1_currency_code:
                raise ValidationError({"v1_currency_code": "Base Currency is required before enabling Automatic balancing."})
            if self.v1_rounding_threshold is None or Decimal(self.v1_rounding_threshold) <= Decimal("0"):
                raise ValidationError({"v1_rounding_threshold": "Rounding threshold must be greater than 0 for Automatic balancing."})
            if self.business_unit_id:
                validate_balancing_account(self.business_unit.domain, self.business_unit, self.v1_credit_account_code, "v1_credit_account_code")
                validate_balancing_account(self.business_unit.domain, self.business_unit, self.v1_debit_account_code, "v1_debit_account_code")

        # Value 2 balancing accounts (validated when Manual balancing is selected or accounts are supplied)
        if self.v2_post_rule == V2PostRule.UNDEFINED and self.v2_balancing_mode != V2BalancingMode.NONE:
            raise ValidationError({"v2_balancing_mode": "Value 2 balancing must be None when Value 2 Post Rule is Undefined."})
        if self.business_unit_id:
            if self.v2_balancing_mode == V2BalancingMode.MANUAL:
                validate_balancing_account(self.business_unit.domain, self.business_unit, self.v2_credit_account_code, "v2_credit_account_code")
                validate_balancing_account(self.business_unit.domain, self.business_unit, self.v2_debit_account_code, "v2_debit_account_code")
            else:
                for acct_field in ("v2_credit_account_code", "v2_debit_account_code"):
                    if getattr(self, acct_field):
                        validate_balancing_account(self.business_unit.domain, self.business_unit, getattr(self, acct_field), acct_field)

        # Value 3 rules
        if not (0 <= int(self.v3_decimal_places) <= 3):
            raise ValidationError({"v3_decimal_places": "Value 3 decimal places must be between 0 and 3."})

        if self.v3_value_type == V3ValueType.NOT_DEFINED:
            if self.v3_post_rule != V3PostRule.UNDEFINED:
                raise ValidationError({"v3_post_rule": "Value 3 post rule must be Undefined when Value 3 is Not Defined."})
            if self.v3_balancing_mode != V3BalancingMode.NONE:
                raise ValidationError({"v3_balancing_mode": "Value 3 balancing must be None when Value 3 is Not Defined."})
        else:
            if not self.v3_currency_code or len(self.v3_currency_code) != 3 or not self.v3_currency_code.isalpha():
                raise ValidationError({"v3_currency_code": "Value 3 Currency Code is mandatory when Value 3 is configured."})
            if self.business_unit_id:
                c3 = CurrencyCode.objects.filter(
                    domain_id=self.business_unit.domain_id,
                    code=self.v3_currency_code,
                    is_active=True,
                ).first()
                if c3 is None:
                    raise ValidationError(
                        {"v3_currency_code": f"Currency code '{self.v3_currency_code}' is not defined/active in this Domain."}
                    )
                if int(self.v3_decimal_places) > c3.decimal_places:
                    raise ValidationError(
                        {
                            "v3_decimal_places": (
                                f"Value 3 decimal places ({self.v3_decimal_places}) cannot exceed "
                                f"{self.v3_currency_code} currency precision ({c3.decimal_places})."
                            )
                        }
                    )
            if self.v3_value_type == V3ValueType.SECOND_BASE and self.v3_post_rule != V3PostRule.ALWAYS_CALCULATED:
                raise ValidationError(
                    {"v3_post_rule": "Second Base Currency must use Always Calculated post rule."}
                )
            if self.v3_value_type == V3ValueType.REPORTING and self.v3_balancing_mode == V3BalancingMode.AUTOMATIC:
                raise ValidationError(
                    {"v3_balancing_mode": "Automatic balancing is only supported when Value 3 is a Second Base Currency."}
                )
            if self.v3_balancing_mode == V3BalancingMode.AUTOMATIC:
                if self.v3_rounding_threshold is None or Decimal(self.v3_rounding_threshold) <= Decimal("0"):
                    raise ValidationError({"v3_rounding_threshold": "Value 3 rounding threshold must be greater than 0."})
                if self.business_unit_id:
                    validate_balancing_account(self.business_unit.domain, self.business_unit, self.v3_credit_account_code, "v3_credit_account_code")
                    validate_balancing_account(self.business_unit.domain, self.business_unit, self.v3_debit_account_code, "v3_debit_account_code")

    def _clean_currency_values_4_to_memo(self):
        """Validate optional Value 4, rate-only Value 5, and statistical Memo Value rules."""
        self.v4_currency_code = (self.v4_currency_code or "").strip().upper()
        self.v5_currency_code = (self.v5_currency_code or "").strip().upper()
        self.v4_credit_account_code = (self.v4_credit_account_code or "").strip().upper()
        self.v4_debit_account_code = (self.v4_debit_account_code or "").strip().upper()
        self.memo_unit_label = (self.memo_unit_label or "").strip() or "Units"

        # ── Value 4 ────────────────────────────────────────────────────────
        if not (0 <= int(self.v4_decimal_places) <= 3):
            raise ValidationError({"v4_decimal_places": "Value 4 decimal places must be between 0 and 3."})

        if not self.v4_enabled:
            if self.v4_currency_mode != V4CurrencyMode.NOT_DEFINED:
                raise ValidationError({"v4_currency_mode": "Value 4 currency mode must be Not Defined when Value 4 is disabled."})
            if self.v4_post_rule != V4PostRule.UNDEFINED:
                raise ValidationError({"v4_post_rule": "Value 4 post rule must be Undefined when Value 4 is disabled."})
            if self.v4_balancing_mode != V4BalancingMode.NONE:
                raise ValidationError({"v4_balancing_mode": "Value 4 balancing must be None when Value 4 is disabled."})
        else:
            if self.v4_currency_mode == V4CurrencyMode.NOT_DEFINED:
                raise ValidationError({"v4_currency_mode": "Select Fixed or Variable currency mode when Value 4 is enabled."})
            if self.v4_post_rule == V4PostRule.UNDEFINED:
                raise ValidationError({"v4_post_rule": "Select a valid Value 4 post rule when Value 4 is enabled."})

            if self.v4_currency_mode == V4CurrencyMode.FIXED:
                if not self.v4_currency_code or len(self.v4_currency_code) != 3 or not self.v4_currency_code.isalpha():
                    raise ValidationError({"v4_currency_code": "Value 4 Currency Code is mandatory for Fixed mode."})
                if self.business_unit_id:
                    c4 = CurrencyCode.objects.filter(
                        domain_id=self.business_unit.domain_id,
                        code=self.v4_currency_code,
                        is_active=True,
                    ).first()
                    if c4 is None:
                        raise ValidationError(
                            {"v4_currency_code": f"Currency code '{self.v4_currency_code}' is not defined/active in this Domain."}
                        )
                    if int(self.v4_decimal_places) > c4.decimal_places:
                        raise ValidationError(
                            {
                                "v4_decimal_places": (
                                    f"Value 4 decimal places ({self.v4_decimal_places}) cannot exceed "
                                    f"{self.v4_currency_code} currency precision ({c4.decimal_places})."
                                )
                            }
                        )
            else:
                # Variable Value 4: cannot fix a currency code, always calculate blindly, or auto-round across mixed currencies
                if self.v4_currency_code:
                    raise ValidationError({"v4_currency_code": "Variable Value 4 must not fix a Currency Code."})
                if self.v4_post_rule == V4PostRule.ALWAYS_CALCULATED:
                    raise ValidationError(
                        {"v4_post_rule": "Variable Value 4 supports Only If Entered or Calculated If Not Entered (not Always Calculated)."}
                    )
                if self.v4_balancing_mode == V4BalancingMode.AUTOMATIC:
                    raise ValidationError(
                        {"v4_balancing_mode": "Variable-set Value 4 balancing only supports None or Manual (Automatic rounding requires Fixed currency)."}
                    )

            if self.v4_balancing_mode == V4BalancingMode.AUTOMATIC:
                if self.v4_rounding_threshold is None or Decimal(self.v4_rounding_threshold) <= Decimal("0"):
                    raise ValidationError({"v4_rounding_threshold": "Value 4 rounding threshold must be greater than 0."})
            if self.business_unit_id:
                if self.v4_balancing_mode in (V4BalancingMode.MANUAL, V4BalancingMode.AUTOMATIC):
                    validate_balancing_account(self.business_unit.domain, self.business_unit, self.v4_credit_account_code, "v4_credit_account_code")
                    validate_balancing_account(self.business_unit.domain, self.business_unit, self.v4_debit_account_code, "v4_debit_account_code")
                else:
                    for acct_field in ("v4_credit_account_code", "v4_debit_account_code"):
                        if getattr(self, acct_field):
                            validate_balancing_account(self.business_unit.domain, self.business_unit, getattr(self, acct_field), acct_field)

        # ── Value 5 (Rate-Only Reference, No Transaction Amount) ───────────
        if not self.v5_enabled:
            if self.v5_post_rule != V5PostRule.UNDEFINED:
                raise ValidationError({"v5_post_rule": "Value 5 post rule must be Undefined when Value 5 is disabled."})
        else:
            if self.v5_post_rule != V5PostRule.RATE_ONLY:
                raise ValidationError({"v5_post_rule": "Enabled Value 5 must use Rate Reference Only (No Amount)."})
            if not self.v5_currency_code or len(self.v5_currency_code) != 3 or not self.v5_currency_code.isalpha():
                raise ValidationError({"v5_currency_code": "Value 5 Currency Code is mandatory when Value 5 is enabled."})
            if self.business_unit_id:
                if not CurrencyCode.objects.filter(
                    domain_id=self.business_unit.domain_id,
                    code=self.v5_currency_code,
                    is_active=True,
                ).exists():
                    raise ValidationError(
                        {"v5_currency_code": f"Currency code '{self.v5_currency_code}' is not defined/active in this Domain."}
                    )
            if int(self.v5_rate_source_value) not in (1, 2, 3):
                raise ValidationError({"v5_rate_source_value": "Value 5 source value must be Value 1, 2, or 3."})
            if int(self.v5_rate_source_value) == 2 and self.v2_post_rule == V2PostRule.UNDEFINED:
                raise ValidationError({"v5_rate_source_value": "Value 5 cannot reference Value 2 while Value 2 is Undefined."})
            if int(self.v5_rate_source_value) == 3 and self.v3_value_type == V3ValueType.NOT_DEFINED:
                raise ValidationError({"v5_rate_source_value": "Value 5 cannot reference Value 3 while Value 3 is Not Defined."})

        # ── Memo Value (Statistical / Quantity, Sign-Preserving) ───────────
        if not (0 <= int(self.memo_decimal_places) <= 3):
            raise ValidationError({"memo_decimal_places": "Memo Value decimal places must be between 0 and 3."})
        if not self.memo_enabled:
            if self.memo_post_rule != MemoPostRule.UNDEFINED:
                raise ValidationError({"memo_post_rule": "Memo post rule must be Undefined when Memo Value is disabled."})
        else:
            if self.memo_post_rule == MemoPostRule.UNDEFINED:
                raise ValidationError({"memo_post_rule": "Select Optional or Required on Memo Accounts when Memo Value is enabled."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


# ── Phase 6 Extension (Stage 1): Business Unit Name & Address Master Data ─────

BU_PRIMARY_ADDRESS_CODE = "0000000000"
SHORT_HEADING_MAX_LEN = 30


def default_short_heading(text: str, max_len: int = SHORT_HEADING_MAX_LEN) -> str:
    """Return a clean shortened heading derived from the operating entity description/name."""
    cleaned = " ".join((text or "").split()).strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[:max_len].rstrip()


class PaymentMethodDirection(models.TextChoices):
    PAYMENT = "PAYMENT", "Supplier Payment"
    RECEIPT = "RECEIPT", "Customer Receipt"
    BOTH = "BOTH", "Payment & Receipt"


class AddressDesignation(models.TextChoices):
    PRIMARY = "PRIMARY", "Primary Business Unit Address"
    REGISTERED = "REGISTERED", "Registered Address"
    PHYSICAL = "PHYSICAL", "Physical Address"
    POSTAL = "POSTAL", "Postal Address"
    DEFAULT_INVOICE = "DEFAULT_INVOICE", "Default Invoice Address"


class PaymentTermsGroup(models.Model):
    """Domain-scoped Payment Terms Group master data (informational at BU level)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="payment_terms_groups",
    )
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=150)
    net_days = models.PositiveSmallIntegerField(
        default=30,
        validators=[MinValueValidator(0), MaxValueValidator(3650)],
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "code"],
                name="uq_bua_pay_terms_domain_code",
            ),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"

    def clean(self):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        if not self.code:
            raise ValidationError({"code": "Payment Terms Group code is required."})
        if not self.name:
            raise ValidationError({"name": "Payment Terms Group name is required."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class PaymentMethod(models.Model):
    """Domain-scoped Payment / Receipt Method master data."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="payment_methods",
    )
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=150)
    direction = models.CharField(
        max_length=16,
        choices=PaymentMethodDirection.choices,
        default=PaymentMethodDirection.BOTH,
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "code"],
                name="uq_bua_pay_method_domain_code",
            ),
        ]

    def __str__(self):
        return f"{self.code} - {self.name} ({self.get_direction_display()})"

    def clean(self):
        self.code = (self.code or "").strip().upper()
        self.name = (self.name or "").strip()
        if not self.code:
            raise ValidationError({"code": "Payment method code is required."})
        if not self.name:
            raise ValidationError({"name": "Payment method name is required."})
        if self.direction not in PaymentMethodDirection.values:
            raise ValidationError({"direction": "Invalid payment method direction."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class AddressRecord(models.Model):
    """Reusable Domain-scoped Address master record shared across BUA and future modules."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="addresses",
    )
    address_code = models.CharField(max_length=20)
    description = models.CharField(max_length=150)
    contact_name = models.CharField(max_length=150, blank=True, default="")
    line_1 = models.CharField(max_length=150, blank=True, default="")
    line_2 = models.CharField(max_length=150, blank=True, default="")
    line_3 = models.CharField(max_length=150, blank=True, default="")
    city = models.CharField(max_length=100, blank=True, default="")
    state_county = models.CharField(max_length=100, blank=True, default="")
    postal_code = models.CharField(max_length=30, blank=True, default="")
    country = models.CharField(max_length=100, blank=True, default="")
    telephone = models.CharField(max_length=40, blank=True, default="")
    alt_telephone = models.CharField(max_length=40, blank=True, default="")
    email = models.EmailField(max_length=254, blank=True, default="")
    notes = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["address_code", "description"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "address_code"],
                name="uq_bua_address_domain_code",
            ),
        ]
        indexes = [
            models.Index(fields=["domain", "description"]),
            models.Index(fields=["domain", "is_active"]),
        ]

    def __str__(self):
        return f"{self.address_code} - {self.description}"

    def clean(self):
        # Preserve leading zeros (e.g. '0000000000' SunSystems BU primary address convention)
        self.address_code = (self.address_code or "").strip().upper()
        self.description = (self.description or "").strip()
        self.email = (self.email or "").strip()
        if not self.address_code:
            raise ValidationError({"address_code": "Address Code is required."})
        if " " in self.address_code:
            raise ValidationError({"address_code": "Address Code cannot contain spaces."})
        if not self.description:
            raise ValidationError({"description": "Address Description is required."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class BusinessUnitNameConfig(models.Model):
    """SunSystems Business Unit Name (BUN) identity & default payment/contact settings."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="bun_configs",
    )
    business_unit = models.OneToOneField(
        BusinessUnit,
        on_delete=models.CASCADE,
        related_name="bun_config",
    )
    lookup_code = models.CharField(max_length=30, blank=True, default="")
    short_heading = models.CharField(max_length=SHORT_HEADING_MAX_LEN, blank=True, default="")
    payment_terms_group = models.ForeignKey(
        PaymentTermsGroup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="business_units",
    )
    email = models.EmailField(max_length=254, blank=True, default="")
    invoice_address = models.ForeignKey(
        AddressRecord,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bun_invoice_targets",
    )
    web_url = models.URLField(max_length=255, blank=True, default="")
    preferred_payment_method = models.ForeignKey(
        PaymentMethod,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="preferred_payment_bus",
    )
    payment_receipt_method = models.ForeignKey(
        PaymentMethod,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="payment_receipt_bus",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_bun_configs",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "lookup_code"],
                condition=~Q(lookup_code=""),
                name="uq_bua_bun_domain_lookup_code",
            ),
        ]
        indexes = [
            models.Index(fields=["domain", "lookup_code"]),
        ]

    def __str__(self):
        return f"BUN {self.business_unit.code} ({self.short_heading or self.business_unit.name})"

    def clean(self):
        self.lookup_code = (self.lookup_code or "").strip().upper()
        self.short_heading = (self.short_heading or "").strip()
        self.email = (self.email or "").strip()
        self.web_url = (self.web_url or "").strip()

        if self.business_unit_id:
            self.domain_id = self.business_unit.domain_id
            if not self.short_heading:
                source_text = self.business_unit.description or self.business_unit.name
                self.short_heading = default_short_heading(source_text)

        if self.payment_terms_group_id:
            if self.payment_terms_group.domain_id != self.domain_id:
                raise ValidationError(
                    {"payment_terms_group": "Payment Terms Group must belong to the same Domain."}
                )
            if not self.payment_terms_group.is_active:
                raise ValidationError({"payment_terms_group": "Selected Payment Terms Group is inactive."})

        if self.invoice_address_id:
            if self.invoice_address.domain_id != self.domain_id:
                raise ValidationError(
                    {"invoice_address": "Invoice Address must belong to the same organization Domain."}
                )
            if not self.invoice_address.is_active:
                raise ValidationError({"invoice_address": "Selected Invoice Address is inactive."})

        if self.preferred_payment_method_id:
            if self.preferred_payment_method.domain_id != self.domain_id:
                raise ValidationError(
                    {"preferred_payment_method": "Preferred Payment Method must belong to the same Domain."}
                )
            if not self.preferred_payment_method.is_active:
                raise ValidationError({"preferred_payment_method": "Selected Preferred Payment Method is inactive."})
            if self.preferred_payment_method.direction == PaymentMethodDirection.RECEIPT:
                raise ValidationError(
                    {"preferred_payment_method": "Selected method is Receipt-only and cannot be used for supplier payments."}
                )

        if self.payment_receipt_method_id:
            if self.payment_receipt_method.domain_id != self.domain_id:
                raise ValidationError(
                    {"payment_receipt_method": "Payment Receipt Method must belong to the same Domain."}
                )
            if not self.payment_receipt_method.is_active:
                raise ValidationError({"payment_receipt_method": "Selected Payment Receipt Method is inactive."})
            if self.payment_receipt_method.direction == PaymentMethodDirection.PAYMENT:
                raise ValidationError(
                    {"payment_receipt_method": "Selected method is Payment-only and cannot be used for customer receipts."}
                )

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class BusinessUnitAddressLink(models.Model):
    """Associates a Business Unit with master AddressRecords by role/designation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business_unit = models.ForeignKey(
        BusinessUnit,
        on_delete=models.CASCADE,
        related_name="address_links",
    )
    address = models.ForeignKey(
        AddressRecord,
        on_delete=models.PROTECT,
        related_name="bu_links",
    )
    designation = models.CharField(
        max_length=24,
        choices=AddressDesignation.choices,
        default=AddressDesignation.PRIMARY,
    )
    notes = models.CharField(max_length=255, blank=True, default="")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_bu_address_links",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["designation"]
        constraints = [
            models.UniqueConstraint(
                fields=["business_unit", "designation"],
                name="uq_bua_bu_address_designation",
            ),
        ]

    def __str__(self):
        return f"{self.business_unit.code} [{self.designation}] -> {self.address.address_code}"

    def clean(self):
        if self.designation not in AddressDesignation.values:
            raise ValidationError({"designation": "Invalid address designation."})
        if self.business_unit_id and self.address_id:
            if self.address.domain_id != self.business_unit.domain_id:
                raise ValidationError(
                    {"address": "Assigned address must belong to the same organization Domain."}
                )
            if not self.address.is_active:
                raise ValidationError({"address": "Assigned address record is inactive."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


# ── Phase 6 Extension (Stage 2+): Processing Jobs & Operator Preferences ──────


class OperationJobType(models.TextChoices):
    TAKE_OFFLINE = "TAKE_OFFLINE", "Take Offline"
    PUT_ONLINE = "PUT_ONLINE", "Put Online"
    MOVE_BU = "MOVE_BU", "Move Business Unit"
    SYNC = "SYNC", "Business Unit Synchronization"
    ARCHIVE = "ARCHIVE", "Business Unit Archive"
    ARCHIVE_DELETE = "ARCHIVE_DELETE", "Delete Archived Data"
    PACK = "PACK", "Pack Business Unit / Group"
    CONVERT_GROUP = "CONVERT_GROUP", "Convert Store Group to Live"
    DELETE_BU = "DELETE_BU", "Delete Business Unit"
    INTEGRITY_CHECK = "INTEGRITY_CHECK", "Check Referential Integrity"
    ENABLE_CONSTRAINTS = "ENABLE_CONSTRAINTS", "Enable Trusted Constraints"
    CLEAR_WORK_TABLES = "CLEAR_WORK_TABLES", "Clear Work Tables"
    HOUSEKEEPING = "HOUSEKEEPING", "Housekeeping"
    UPDATE_BASE_LANGUAGE = "UPDATE_BASE_LANGUAGE", "Update Base Language Descriptions"
    AMEND_BASE_LANGUAGE = "AMEND_BASE_LANGUAGE", "Amend Base Language"
    RECREATE_FOREIGN_KEYS = "RECREATE_FOREIGN_KEYS", "Recreate Missing Foreign Keys"


class OperationJobStatus(models.TextChoices):
    QUEUED = "QUEUED", "Queued"
    PREPARING = "PREPARING", "Preparing"
    VALIDATING = "VALIDATING", "Validating"
    READY = "READY", "Ready"
    RUNNING = "RUNNING", "Running"
    FINALIZING = "FINALIZING", "Finalizing"
    COMPLETED = "COMPLETED", "Completed"
    COMPLETED_WITH_EXCLUSIONS = "COMPLETED_WITH_EXCLUSIONS", "Completed with Exclusions"
    COMPLETED_WITH_ERRORS = "COMPLETED_WITH_ERRORS", "Completed with Errors"
    FAILED = "FAILED", "Failed"
    CANCELLED = "CANCELLED", "Cancelled"


class BUAOperationJob(models.Model):
    """Shared durable processing job record tracking BUA lifecycle and long-running jobs."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operation_type = models.CharField(max_length=32, choices=OperationJobType.choices, db_index=True)
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="bua_operation_jobs",
    )
    domain = models.ForeignKey(
        Domain,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="operation_jobs",
    )
    group = models.ForeignKey(
        BusinessUnitGroup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="operation_jobs",
    )
    business_unit = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="operation_jobs",
    )
    entity_type_snapshot = models.CharField(max_length=30, blank=True, default="")
    entity_code_snapshot = models.CharField(max_length=32, blank=True, default="")
    entity_name_snapshot = models.CharField(max_length=150, blank=True, default="")

    status = models.CharField(
        max_length=32,
        choices=OperationJobStatus.choices,
        default=OperationJobStatus.QUEUED,
        db_index=True,
    )
    stage = models.CharField(max_length=64, blank=True, default="Queued")
    progress_percent = models.PositiveSmallIntegerField(
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    records_total = models.PositiveIntegerField(default=0)
    records_processed = models.PositiveIntegerField(default=0)
    records_succeeded = models.PositiveIntegerField(default=0)
    records_excluded = models.PositiveIntegerField(default=0)
    records_failed = models.PositiveIntegerField(default=0)
    warnings_json = models.JSONField(default=list, blank=True)
    result_summary_json = models.JSONField(default=dict, blank=True)
    error_details = models.TextField(blank=True, default="")
    checkpoint_json = models.JSONField(default=dict, blank=True)
    comment = models.CharField(max_length=255, blank=True, default="")

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="requested_bua_jobs",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["domain", "operation_type", "status"]),
            models.Index(fields=["business_unit", "status"]),
        ]

    def __str__(self):
        return f"{self.operation_type} ({self.entity_code_snapshot or 'DOMAIN'}) - {self.status}"


class OperatorPreference(models.Model):
    """Stores an operator's default Business Unit selection for safe login/fallback handling."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bua_preference",
    )
    default_business_unit = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="default_for_operators",
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        bu_code = self.default_business_unit.code if self.default_business_unit_id else "None"
        return f"{self.user.email} -> Default BU: {bu_code}"

    def clean(self):
        if self.default_business_unit_id and getattr(self.user, "organization_id", None):
            if self.default_business_unit.domain.organization_id != self.user.organization_id:
                raise ValidationError(
                    {"default_business_unit": "Default business unit must belong to your organization."}
                )

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


# ── Phase 6 Extension (Stage 3): Business Unit Synchronization Engine ────────


class SyncStatus(models.TextChoices):
    NOT_REQUIRED = "NOT_REQUIRED", "Not Required"
    SYNCHRONIZATION_REQUIRED = "SYNCHRONIZATION_REQUIRED", "Synchronization Required"
    READY_FOR_VALIDATION = "READY_FOR_VALIDATION", "Ready for Validation"
    VALIDATION_IN_PROGRESS = "VALIDATION_IN_PROGRESS", "Validation in Progress"
    READY_FOR_SYNCHRONIZATION = "READY_FOR_SYNCHRONIZATION", "Ready for Synchronization"
    FAILED_VALIDATION = "FAILED_VALIDATION", "Failed Validation"
    SYNCHRONIZING = "SYNCHRONIZING", "Synchronizing"
    COMPLETED = "COMPLETED", "Completed"
    FAILED_SYNCHRONIZATION = "FAILED_SYNCHRONIZATION", "Failed Synchronization"


class SyncTargetMode(models.TextChoices):
    DOMAIN = "DOMAIN", "Organization Domain"
    PACKED_SNAPSHOT = "PACKED_SNAPSHOT", "Packed Store Snapshot"


class SyncObjectResult(models.TextChoices):
    PASSED = "PASSED", "Passed"
    RESOLVED = "RESOLVED", "Resolved"
    FAILED = "FAILED", "Failed"
    VERIFICATION_REQUIRED = "VERIFICATION_REQUIRED", "Verification Required"


class SyncResolutionChoice(models.TextChoices):
    UNRESOLVED = "UNRESOLVED", "Unresolved"
    USE_TARGET = "USE_TARGET", "Use Target (Overwrite Target with Source)"
    USE_SOURCE = "USE_SOURCE", "Use Source (Retain Target Record)"
    CREATE_NEW = "CREATE_NEW", "Create New"
    CREATE_IN_TARGET = "CREATE_IN_TARGET", "Create in Target"
    MAP_TO_EXISTING = "MAP_TO_EXISTING", "Map to Existing"
    IGNORE = "IGNORE", "Ignore"


class SyncJob(models.Model):
    """Master-data reconciliation & reference-resolution job for a Business Unit or Group."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operation_job = models.OneToOneField(
        BUAOperationJob,
        on_delete=models.CASCADE,
        related_name="sync_job",
    )
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="sync_jobs",
    )
    source_group = models.ForeignKey(
        BusinessUnitGroup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sync_jobs",
    )
    source_bu = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sync_jobs",
    )
    entity_type = models.CharField(max_length=20, default="BUSINESS_UNIT")
    target_mode = models.CharField(
        max_length=24,
        choices=SyncTargetMode.choices,
        default=SyncTargetMode.DOMAIN,
    )
    sync_status = models.CharField(
        max_length=32,
        choices=SyncStatus.choices,
        default=SyncStatus.READY_FOR_VALIDATION,
        db_index=True,
    )
    is_group_batch = models.BooleanField(default=False)
    unit_results_json = models.JSONField(default=list, blank=True)
    validation_summary_json = models.JSONField(default=dict, blank=True)
    completion_report_json = models.JSONField(default=dict, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sync_jobs",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["domain", "sync_status"]),
            models.Index(fields=["source_group", "sync_status"]),
            models.Index(fields=["source_bu", "sync_status"]),
        ]

    def __str__(self):
        target = self.source_bu.code if self.source_bu_id else (self.source_group.code if self.source_group_id else self.domain.code)
        return f"SyncJob({target}) [{self.sync_status}]"


class SyncObjectSummary(models.Model):
    """Per-object calculated counts and validation outcome for a Synchronization Job."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sync_job = models.ForeignKey(
        SyncJob,
        on_delete=models.CASCADE,
        related_name="object_summaries",
    )
    object_type = models.CharField(max_length=48)
    object_label = models.CharField(max_length=100)

    total_count = models.PositiveIntegerField(default=0)
    reserved_count = models.PositiveIntegerField(default=0)
    ignored_count = models.PositiveIntegerField(default=0)
    created_using_source_count = models.PositiveIntegerField(default=0)
    map_to_existing_count = models.PositiveIntegerField(default=0)
    mapped_to_new_name_count = models.PositiveIntegerField(default=0)
    target_used_count = models.PositiveIntegerField(default=0)
    target_overwritten_count = models.PositiveIntegerField(default=0)
    target_refreshed_count = models.PositiveIntegerField(default=0)
    unresolved_count = models.PositiveIntegerField(default=0)

    validation_result = models.CharField(
        max_length=32,
        choices=SyncObjectResult.choices,
        default=SyncObjectResult.VERIFICATION_REQUIRED,
    )
    validation_notes = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["object_label", "object_type"]
        constraints = [
            models.UniqueConstraint(fields=["sync_job", "object_type"], name="uq_bua_sync_summary_job_obj"),
        ]

    def __str__(self):
        return f"{self.object_label} ({self.validation_result})"


class SyncConflictItem(models.Model):
    """Field-level difference and reference-resolution record within a Synchronization Job."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sync_job = models.ForeignKey(
        SyncJob,
        on_delete=models.CASCADE,
        related_name="conflict_items",
    )
    business_unit = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sync_conflict_items",
    )
    business_unit_code = models.CharField(max_length=10, blank=True, default="")
    object_type = models.CharField(max_length=48, db_index=True)
    object_label = models.CharField(max_length=100)
    record_code = models.CharField(max_length=64, db_index=True)
    parent_record_code = models.CharField(max_length=64, blank=True, default="")

    is_mandatory = models.BooleanField(default=False)
    is_reserved = models.BooleanField(default=False)
    referenced_by_mandatory = models.BooleanField(default=False)
    exists_in_target = models.BooleanField(default=False)

    source_payload = models.JSONField(default=dict, blank=True)
    target_payload = models.JSONField(default=dict, blank=True)
    diff_fields = models.JSONField(default=list, blank=True)
    children_preview = models.JSONField(default=list, blank=True)
    available_target_codes = models.JSONField(default=list, blank=True)

    proposed_resolution = models.CharField(
        max_length=24,
        choices=SyncResolutionChoice.choices,
        default=SyncResolutionChoice.UNRESOLVED,
    )
    resolution = models.CharField(
        max_length=24,
        choices=SyncResolutionChoice.choices,
        default=SyncResolutionChoice.UNRESOLVED,
        db_index=True,
    )
    mapped_target_code = models.CharField(max_length=64, blank=True, default="")
    new_target_code = models.CharField(max_length=64, blank=True, default="")

    validation_result = models.CharField(
        max_length=32,
        choices=SyncObjectResult.choices,
        default=SyncObjectResult.VERIFICATION_REQUIRED,
        db_index=True,
    )
    validation_message = models.CharField(max_length=255, blank=True, default="")

    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="resolved_sync_items",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["object_type", "business_unit_code", "record_code"]
        indexes = [
            models.Index(fields=["sync_job", "object_type", "resolution"]),
            models.Index(fields=["sync_job", "validation_result"]),
        ]

    def __str__(self):
        return f"{self.object_type}:{self.record_code} [{self.resolution}]"


# ── Phase 6 Extension (Stage 4): Business Unit Archiving ─────────────────────


class ArchiveJob(models.Model):
    """Durable Business Unit Archive / Archive Delete-Only job & history record."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operation_job = models.OneToOneField(
        BUAOperationJob,
        on_delete=models.CASCADE,
        related_name="archive_job",
    )
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="bua_archive_jobs",
    )
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="archive_jobs",
    )
    live_bu = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="outgoing_archive_jobs",
    )
    archive_bu = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="incoming_archive_jobs",
    )
    live_bu_code = models.CharField(max_length=10, db_index=True)
    archive_bu_code = models.CharField(max_length=10, db_index=True)
    archive_code = models.CharField(max_length=40, db_index=True)

    is_delete_only = models.BooleanField(default=False)
    ledger_archive_requested = models.BooleanField(default=False)
    archive_period = models.PositiveSmallIntegerField(null=True, blank=True)
    order_fulfilment_archive_requested = models.BooleanField(default=False)
    archive_cutoff_date = models.DateField(null=True, blank=True)

    switch_off_detail_auditing = models.BooleanField(default=False)
    generate_failure_reasons = models.BooleanField(default=True)
    previous_audit_config_snapshot = models.JSONField(default=dict, blank=True)
    audit_restored_verified = models.BooleanField(default=True)

    # Category counts use int where module adapter is implemented and null where module is unimplemented
    totals_by_category = models.JSONField(default=dict, blank=True)
    stage_checkpoints_json = models.JSONField(default=dict, blank=True)
    cancellation_requested = models.BooleanField(default=False)
    comment = models.CharField(max_length=255, blank=True, default="")

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="requested_archive_jobs",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["domain", "archive_code"], name="uq_bua_archive_job_domain_code"),
        ]
        indexes = [
            models.Index(fields=["domain", "live_bu_code", "created_at"]),
            models.Index(fields=["domain", "archive_bu_code", "created_at"]),
        ]

    def __str__(self):
        mode = "DELETE_ONLY" if self.is_delete_only else "ARCHIVE"
        return f"{self.archive_code} ({self.live_bu_code} -> {self.archive_bu_code}) [{mode}]"


class ArchiveFailureReason(models.Model):
    """Per-transaction exclusion / failure reason generated during archive processing."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    archive_job = models.ForeignKey(
        ArchiveJob,
        on_delete=models.CASCADE,
        related_name="failure_reasons",
    )
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="archive_failure_reasons",
    )
    archive_code = models.CharField(max_length=40, db_index=True)
    business_unit_code = models.CharField(max_length=10, db_index=True)
    transaction_type = models.CharField(max_length=48, db_index=True)
    transaction_id = models.CharField(max_length=80)
    transaction_reference = models.CharField(max_length=120, blank=True, default="")
    failure_reason = models.TextField()
    is_active_latest = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "transaction_type", "transaction_reference"]
        indexes = [
            models.Index(fields=["domain", "is_active_latest", "transaction_type"]),
            models.Index(fields=["domain", "business_unit_code", "archive_code"]),
        ]

    def __str__(self):
        return f"{self.archive_code} | {self.transaction_type} {self.transaction_reference or self.transaction_id}"


class ArchivedRecordTrace(models.Model):
    """
    Immutable source-to-archive transfer trace for shared transaction tables.
    Prevents double-archiving, preserves original IDs/references, and tracks Delete Only cleanup.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    archive_job = models.ForeignKey(
        ArchiveJob,
        on_delete=models.PROTECT,
        related_name="archived_traces",
    )
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="archived_traces",
    )
    source_bu = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="archived_outgoing_traces",
    )
    archive_bu = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="archived_incoming_traces",
    )
    source_bu_code = models.CharField(max_length=10)
    archive_bu_code = models.CharField(max_length=10)
    module_key = models.CharField(max_length=40)
    category_key = models.CharField(max_length=48)
    original_record_id = models.CharField(max_length=80)
    original_reference = models.CharField(max_length=120, blank=True, default="")
    original_ledger_or_doc_type = models.CharField(max_length=64, blank=True, default="")
    payload_snapshot = models.JSONField(default=dict, blank=True)
    batch_number = models.PositiveIntegerField(default=1)
    transferred_at = models.DateTimeField(auto_now_add=True)
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-transferred_at", "category_key"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "module_key", "original_record_id"],
                condition=Q(deleted_at__isnull=True),
                name="uq_bua_archived_trace_active_record",
            ),
        ]
        indexes = [
            models.Index(fields=["domain", "archive_bu_code", "deleted_at"]),
            models.Index(fields=["archive_job", "category_key"]),
        ]

    def __str__(self):
        return f"{self.category_key}:{self.original_reference or self.original_record_id} ({self.source_bu_code} -> {self.archive_bu_code})"


# ── Phase 6 Extension (Stage 5): Packing & Store-to-Live Conversion ──────────


class PackManifest(models.Model):
    """Manifest & Domain snapshot captured when packing Live Business Unit(s) into Store / Packed Store."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operation_job = models.OneToOneField(
        BUAOperationJob,
        on_delete=models.CASCADE,
        related_name="pack_manifest",
    )
    organization = models.ForeignKey(
        "licensing.ClientOrganization",
        on_delete=models.PROTECT,
        related_name="bua_pack_manifests",
    )
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="pack_manifests",
    )
    source_group = models.ForeignKey(
        BusinessUnitGroup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="outgoing_pack_manifests",
    )
    source_bu = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="outgoing_pack_manifests",
    )
    target_group = models.ForeignKey(
        BusinessUnitGroup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="incoming_pack_manifests",
    )
    target_group_type = models.CharField(max_length=20, choices=GroupType.choices)
    pack_code = models.CharField(max_length=40, db_index=True)
    source_group_code = models.CharField(max_length=20, blank=True, default="")
    source_bu_codes = models.JSONField(default=list, blank=True)
    target_group_code = models.CharField(max_length=20, blank=True, default="")
    packed_bu_ids = models.JSONField(default=list, blank=True)

    suppress_transactions = models.BooleanField(default=False)
    reporting_backup_set = models.BooleanField(default=False)
    reporting_backup_snapshot = models.JSONField(default=dict, blank=True)
    domain_snapshot = models.JSONField(default=dict, blank=True)

    included_categories = models.JSONField(default=list, blank=True)
    excluded_categories = models.JSONField(default=list, blank=True)
    objects_copied = models.PositiveIntegerField(default=0)
    objects_skipped = models.PositiveIntegerField(default=0)
    unit_results_json = models.JSONField(default=list, blank=True)

    schema_version = models.CharField(max_length=32, default="1.0")
    erp_version = models.CharField(max_length=48, default="FSE-ERP-BUA-6")
    comment = models.CharField(max_length=255, blank=True, default="")

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="requested_pack_manifests",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["domain", "pack_code"], name="uq_bua_pack_manifest_domain_code"),
        ]
        indexes = [
            models.Index(fields=["domain", "target_group_code", "created_at"]),
        ]

    def __str__(self):
        return f"{self.pack_code} ({','.join(self.source_bu_codes or [])} -> {self.target_group_code})"


# ── Phase 6 Extension (Stage 7): Advanced Business Unit Administration ───────


class IntegrityIssueSeverity(models.TextChoices):
    ERROR = "ERROR", "Error"
    WARNING = "WARNING", "Warning"


class IntegrityIssue(models.Model):
    """Referential integrity or constraint validation error detected by Stage 7 checks."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operation_job = models.ForeignKey(
        BUAOperationJob,
        on_delete=models.CASCADE,
        related_name="integrity_issues",
    )
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="integrity_issues",
    )
    entity_type = models.CharField(max_length=32, blank=True, default="")
    entity_code = models.CharField(max_length=32, blank=True, default="")
    table_or_object = models.CharField(max_length=80, db_index=True)
    record_identifier = models.CharField(max_length=120, blank=True, default="")
    expected_relationship = models.CharField(max_length=255)
    actual_relationship = models.CharField(max_length=255)
    description = models.TextField()
    severity = models.CharField(
        max_length=16,
        choices=IntegrityIssueSeverity.choices,
        default=IntegrityIssueSeverity.ERROR,
        db_index=True,
    )
    recommended_correction = models.TextField(blank=True, default="")
    is_resolved = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "severity", "table_or_object", "record_identifier"]
        indexes = [
            models.Index(fields=["operation_job", "severity"]),
            models.Index(fields=["domain", "is_resolved", "created_at"]),
        ]

    def __str__(self):
        return f"[{self.severity}] {self.table_or_object} ({self.record_identifier or self.entity_code})"


class LocalizationObjectType(models.TextChoices):
    FILTER = "FILTER", "Filter"
    DOCUMENT_FORMAT = "DOCUMENT_FORMAT", "Document Format"
    ROLE = "ROLE", "Role"
    SYSTEM_DESCRIPTION = "SYSTEM_DESCRIPTION", "System Description"


class LocalizationText(models.Model):
    """Domain-scoped localized system descriptions supporting standard refresh vs custom preservation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="localization_texts",
    )
    language_code = models.CharField(max_length=16, db_index=True)
    object_type = models.CharField(
        max_length=32,
        choices=LocalizationObjectType.choices,
        default=LocalizationObjectType.SYSTEM_DESCRIPTION,
    )
    object_key = models.CharField(max_length=80)
    is_user_custom = models.BooleanField(default=False, db_index=True)
    description = models.CharField(max_length=255)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_localization_texts",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["language_code", "object_type", "object_key"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "language_code", "object_type", "object_key"],
                name="uq_bua_localization_domain_lang_obj_key",
            ),
        ]
        indexes = [
            models.Index(fields=["domain", "language_code", "is_user_custom"]),
        ]

    def __str__(self):
        return f"{self.language_code} | {self.object_type}:{self.object_key}"

    def clean(self):
        self.language_code = (self.language_code or "").strip()
        self.object_key = (self.object_key or "").strip().upper()
        self.description = (self.description or "").strip()
        if not self.language_code:
            raise ValidationError({"language_code": "Language code is required."})
        if not self.object_key:
            raise ValidationError({"object_key": "Object key is required."})
        if not self.description:
            raise ValidationError({"description": "Description text is required."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class WorkTableCleanupPolicy(models.Model):
    """Configurable retention policy for Clear Work Tables across BUA and registered ERP modules."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="work_table_policies",
    )
    business_unit = models.ForeignKey(
        BusinessUnit,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="work_table_policies",
    )
    transfer_desk_days = models.PositiveSmallIntegerField(default=30, validators=[MinValueValidator(0), MaxValueValidator(3650)])
    reconciliation_mgr_days = models.PositiveSmallIntegerField(default=30, validators=[MinValueValidator(0), MaxValueValidator(3650)])
    control_desk_days = models.PositiveSmallIntegerField(default=30, validators=[MinValueValidator(0), MaxValueValidator(3650)])
    control_desk_interface_days = models.PositiveSmallIntegerField(default=14, validators=[MinValueValidator(0), MaxValueValidator(3650)])
    stale_session_days = models.PositiveSmallIntegerField(default=7, validators=[MinValueValidator(0), MaxValueValidator(3650)])
    expired_lock_days = models.PositiveSmallIntegerField(default=7, validators=[MinValueValidator(0), MaxValueValidator(3650)])
    draft_sync_days = models.PositiveSmallIntegerField(default=30, validators=[MinValueValidator(0), MaxValueValidator(3650)])
    is_scheduled = models.BooleanField(default=False)
    last_run_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="work_table_policies",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["domain", "-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain"],
                condition=Q(business_unit__isnull=True),
                name="uq_bua_work_policy_domain_default",
            ),
            models.UniqueConstraint(
                fields=["domain", "business_unit"],
                condition=Q(business_unit__isnull=False),
                name="uq_bua_work_policy_domain_bu",
            ),
        ]

    def __str__(self):
        target = self.business_unit.code if self.business_unit_id else self.domain.code
        return f"WorkTablePolicy({target})"
