"""
audit/models.py

Immutable audit log for the financial system.
Captures authentication, licensing, and system access events.
"""
from django.db import models
from django.conf import settings
import uuid


class AuditEvent(models.TextChoices):
    # Authentication events
    USER_LOGIN = "user.login", "User Login"
    USER_LOGIN_FAILED = "user.login_failed", "Login Failed"
    USER_BREAK_GLASS_LOGIN = "user.break_glass_login", "Break-Glass Login (Emergency Native Auth)"
    USER_BREAK_GLASS_LOGIN_FAILED = "user.break_glass_login_failed", "Break-Glass Login Failed"
    USER_MFA_ENABLED = "user.mfa_enabled", "MFA Enabled"
    USER_MFA_DISABLED = "user.mfa_disabled", "MFA Disabled"
    USER_PASSWORD_CHANGED = "user.password_changed", "Password Changed"
    USER_PASSWORD_RESET = "user.password_reset", "Password Reset"
    
    # User lifecycle
    USER_CREATED = "user.created", "User Created"
    USER_UPDATED = "user.updated", "User Updated"
    USER_DELETED = "user.deleted", "User Deleted"
    USER_ACTIVATED = "user.activated", "User Activated"
    USER_DEACTIVATED = "user.deactivated", "User Deactivated"
    
    # Organization events
    ORGANIZATION_CREATED = "organization.created", "Organization Created"
    ORGANIZATION_UPDATED = "organization.updated", "Organization Updated"
    ORGANIZATION_DELETED = "organization.deleted", "Organization Deleted"
    
    # Licensing events
    LICENSE_GRANTED = "license.granted", "System License Granted"
    LICENSE_REVOKED = "license.revoked", "System License Revoked"
    LICENSE_EXPIRED = "license.expired", "System License Expired"
    
    # System role events
    SYSTEM_ROLE_GRANTED = "system_role.granted", "System Role Granted"
    SYSTEM_ROLE_REVOKED = "system_role.revoked", "System Role Revoked"
    SYSTEM_ROLE_UPDATED = "system_role.updated", "System Role Updated"
    
    # Launcher/SSO events
    SYSTEM_ACCESS_GRANTED = "system_access.granted", "System Access Granted (SSO Redirect)"
    SYSTEM_ACCESS_DENIED = "system_access.denied", "System Access Denied (Not Provisioned)"
    SYSTEM_ACCESS_BLOCKED = "system_access.blocked", "System Access Blocked (Not Licensed)"

    # Business Unit Administration (BUA) events
    BUA_DOMAIN_PROVISIONED = "bua.domain_provisioned", "BUA Domain Provisioned"
    BUA_GROUP_CREATED = "bua.group_created", "BUA Group Created"
    BUA_GROUP_AMENDED = "bua.group_amended", "BUA Group Amended"
    BUA_GROUP_RENAMED = "bua.group_renamed", "BUA Group Renamed"
    BUA_UNIT_CREATED = "bua.unit_created", "BUA Business Unit Created"
    BUA_UNIT_AMENDED = "bua.unit_amended", "BUA Business Unit Amended"
    BUA_UNIT_COPIED = "bua.unit_copied", "BUA Business Unit Copied"
    BUA_UNIT_MOVED = "bua.unit_moved", "BUA Business Unit Moved"
    BUA_UNIT_DELETED = "bua.unit_deleted", "BUA Business Unit Deleted"
    BUA_NAME_UPDATED = "bua.name_updated", "BUA Business Unit Name Updated"
    BUA_ADDRESS_UPDATED = "bua.address_updated", "BUA Business Unit Address Updated"
    BUA_SETUP_UPDATED = "bua.setup_updated", "BUA Business Unit Setup Updated"
    BUA_STATUS_CHANGED = "bua.status_changed", "BUA Connection Status Changed"
    BUA_SYNCHRONIZED = "bua.synchronized", "BUA Domain Synchronized"
    BUA_ARCHIVED = "bua.archived", "BUA Business Unit Archived"
    BUA_ARCHIVE_DELETED = "bua.archive_deleted", "BUA Archived Data Deleted"
    BUA_PACKED = "bua.packed", "BUA Business Unit Packed"
    BUA_CONVERTED_TO_LIVE = "bua.converted_to_live", "BUA Store Group Converted to Live"
    BUA_ADVANCED_ADMIN = "bua.advanced_admin", "BUA Advanced Administration"
    BUA_LANGUAGE_UPDATED = "bua.language_updated", "BUA Base Language Updated"
    BUA_OPERATION_JOB = "bua.operation_job", "BUA Operation Job"
    BUA_CROSS_ORG_ACCESS = "bua.cross_org_access", "BUA Cross-Organization Administration"

    # Phase 7: Multi-Ledger & Setup Dependency events
    LEDGER_BOOK_CREATED = "ledger.book_created", "Ledger Book Created"
    LEDGER_BOOK_AMENDED = "ledger.book_amended", "Ledger Book Amended"
    LEDGER_BOOK_STATUS_CHANGED = "ledger.book_status_changed", "Ledger Book Status Changed"
    BUDGET_LABEL_SAVED = "ledger.budget_label_saved", "Budget Label Saved"
    LEDGER_SETUP_UPDATED = "ledger.setup_updated", "Ledger Setup Updated"
    LEDGER_ASSIGNMENTS_UPDATED = "ledger.assignments_updated", "Business Unit Ledger Assignments Updated"
    REPORT_MODEL_SAVED = "ledger.report_model_saved", "Report Model Updated"
    FILTER_DICT_REGENERATED = "ledger.filter_dict_regenerated", "Filter Data Dictionary Regenerated"
    BUA_REPORT_GENERATED = "bua.report_generated", "BUA Administration Report Generated"


class AuditLog(models.Model):
    """Append-only audit log. Never update or delete rows."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.CharField(max_length=60, choices=AuditEvent.choices, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name="audit_logs"
    )
    # Generic FK to any object
    object_type = models.CharField(max_length=60, blank=True)
    object_id = models.CharField(max_length=40, blank=True, db_index=True)
    object_repr = models.CharField(max_length=255, blank=True)
    # Structured diff / context
    changes = models.JSONField(default=dict, blank=True)
    # Request metadata
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-timestamp"]
        # Prevent accidental updates
        default_permissions = ("view",)

    def __str__(self):
        return f"{self.timestamp.isoformat()} | {self.event} | {self.actor}"

    def save(self, *args, **kwargs):
        if self.pk and AuditLog.objects.filter(pk=self.pk).exists():
            raise ValueError("Audit log entries are immutable")
        super().save(*args, **kwargs)
