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

from django.conf import settings
from django.core.exceptions import ValidationError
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
    DATA_ACCESS = "DATA_ACCESS", "Data Access"
    SESSION = "SESSION", "Operator Session"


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
        """Capture lightweight Domain reference snapshot for Packed Store groups."""
        return {
            "domain_id": str(self.id),
            "domain_code": self.code,
            "domain_name": self.name,
            "organization_id": str(self.organization_id),
            "organization_code": self.organization.code,
            "language_code": self.language_code,
            "language_description": self.language_description,
            "captured_at": timezone.now().isoformat(),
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
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)

    class Meta:
        ordering = ["-occurred_at"]
        default_permissions = ("view",)
        indexes = [
            models.Index(fields=["domain", "occurred_at"]),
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
