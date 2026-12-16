"""
bua/services_access.py

Phase 6 services for Business Unit Data Access Security, Business Unit Access Groups,
Exclusive Operation Locks, SSC Configuration/Connectivity Verification, and reusable
operational ERP module authorization enforcement.
"""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import Role
from audit.models import AuditEvent

from .models import (
    ArchiveDesignation,
    AuditEntityType,
    AuditResult,
    BusinessUnit,
    BusinessUnitOperationLock,
    BusinessUnitUserAccess,
    ConnectionStatus,
    ConnectivityStatus,
    DataAccessGroup,
    DataAccessGroupMember,
    Domain,
    SetupStatus,
)
from .permissions import (
    ADMIN_ROLES,
    READ_ROLES,
    is_platform_admin,
    normalized_role,
    scope_business_units_for_user,
)
from .services import ConflictError, _ensure_domain_admin_access, record_bua_audit

User = get_user_model()


# ── Data Access Group & Member Management ────────────────────────────────────


@transaction.atomic
def create_data_access_group(
    *,
    domain: Domain,
    code: str,
    name: str,
    description: str = "",
    is_active: bool = True,
    actor,
    comment: str = "",
    request=None,
) -> DataAccessGroup:
    _ensure_domain_admin_access(actor, domain)
    cleaned_code = (code or "").strip().upper()
    if DataAccessGroup.objects.filter(domain=domain, code=cleaned_code).exists():
        raise ConflictError(f"Data Access Group '{cleaned_code}' already exists in Domain '{domain.name}'.")

    dag = DataAccessGroup.objects.create(
        domain=domain,
        code=cleaned_code,
        name=(name or "").strip(),
        description=(description or "").strip(),
        is_active=bool(is_active),
    )
    record_bua_audit(
        entity_type=AuditEntityType.DATA_ACCESS,
        entity_id=str(dag.id),
        entity_code=dag.code,
        action_code="CREATE_DAG",
        action_description=f"Created Data Access Group '{dag.code}' ({dag.name})",
        operator=actor,
        domain=domain,
        new_values={"code": dag.code, "name": dag.name, "is_active": dag.is_active},
        comment=comment or f"Created Data Access Group {dag.code}",
        request=request,
        central_event=AuditEvent.BUA_SETUP_UPDATED,
    )
    return dag


@transaction.atomic
def update_data_access_group(
    *,
    dag: DataAccessGroup,
    name: str | None = None,
    description: str | None = None,
    is_active: bool | None = None,
    actor,
    comment: str = "",
    request=None,
) -> DataAccessGroup:
    _ensure_domain_admin_access(actor, dag.domain)
    prev = {"name": dag.name, "description": dag.description, "is_active": dag.is_active}
    if name is not None:
        dag.name = name.strip()
    if description is not None:
        dag.description = description.strip()
    if is_active is not None:
        dag.is_active = bool(is_active)
    dag.save()
    new = {"name": dag.name, "description": dag.description, "is_active": dag.is_active}
    record_bua_audit(
        entity_type=AuditEntityType.DATA_ACCESS,
        entity_id=str(dag.id),
        entity_code=dag.code,
        action_code="AMEND_DAG",
        action_description=f"Updated Data Access Group '{dag.code}'",
        operator=actor,
        domain=dag.domain,
        previous_values=prev,
        new_values=new,
        comment=comment or f"Updated Data Access Group {dag.code}",
        request=request,
        central_event=AuditEvent.BUA_SETUP_UPDATED,
    )
    return dag


@transaction.atomic
def add_dag_member(
    *,
    dag: DataAccessGroup,
    user,
    granted_by,
    comment: str = "",
    request=None,
) -> DataAccessGroupMember:
    _ensure_domain_admin_access(granted_by, dag.domain)
    if user.organization_id != dag.domain.organization_id:
        raise ValidationError("Users can only belong to Data Access Groups in their own organization.")

    member, created = DataAccessGroupMember.objects.get_or_create(
        data_access_group=dag,
        user=user,
        defaults={"granted_by": granted_by},
    )
    if created:
        record_bua_audit(
            entity_type=AuditEntityType.DATA_ACCESS,
            entity_id=str(dag.id),
            entity_code=dag.code,
            action_code="GRANT_DAG_MEMBER",
            action_description=f"Added {user.email} to Data Access Group '{dag.code}'",
            operator=granted_by,
            domain=dag.domain,
            new_values={"user_id": str(user.id), "email": user.email, "dag_code": dag.code},
            comment=comment or f"Granted {user.email} membership in {dag.code}",
            request=request,
            central_event=AuditEvent.BUA_SETUP_UPDATED,
        )
    return member


@transaction.atomic
def remove_dag_member(
    *,
    dag: DataAccessGroup,
    user,
    actor,
    comment: str = "",
    request=None,
) -> bool:
    _ensure_domain_admin_access(actor, dag.domain)
    deleted, _ = DataAccessGroupMember.objects.filter(data_access_group=dag, user=user).delete()
    if deleted:
        record_bua_audit(
            entity_type=AuditEntityType.DATA_ACCESS,
            entity_id=str(dag.id),
            entity_code=dag.code,
            action_code="REVOKE_DAG_MEMBER",
            action_description=f"Removed {user.email} from Data Access Group '{dag.code}'",
            operator=actor,
            domain=dag.domain,
            previous_values={"user_id": str(user.id), "email": user.email, "dag_code": dag.code},
            comment=comment or f"Revoked {user.email} membership from {dag.code}",
            request=request,
            central_event=AuditEvent.BUA_SETUP_UPDATED,
        )
    return bool(deleted)


# ── Per-Business Unit Direct User Access Grants ──────────────────────────────


@transaction.atomic
def grant_bu_user_access(
    *,
    bu: BusinessUnit,
    user,
    read_only: bool = False,
    granted_by,
    comment: str = "",
    request=None,
) -> BusinessUnitUserAccess:
    _ensure_domain_admin_access(granted_by, bu.domain)
    if user.organization_id != bu.domain.organization_id:
        raise ValidationError("Cannot grant access to a business unit outside the user's organization.")

    effective_read_only = True if normalized_role(user) == Role.AUDITOR else bool(read_only)
    grant, _ = BusinessUnitUserAccess.objects.update_or_create(
        business_unit=bu,
        user=user,
        defaults={"read_only": effective_read_only, "granted_by": granted_by},
    )
    record_bua_audit(
        entity_type=AuditEntityType.DATA_ACCESS,
        entity_id=str(bu.id),
        entity_code=bu.code,
        action_code="GRANT_BU_ACCESS",
        action_description=(
            f"Granted {'read-only' if effective_read_only else 'operational'} access to {user.email} on {bu.code}"
        ),
        operator=granted_by,
        domain=bu.domain,
        new_values={
            "user_id": str(user.id),
            "email": user.email,
            "business_unit_code": bu.code,
            "read_only": effective_read_only,
        },
        comment=comment or f"Updated direct user access for {user.email} on {bu.code}",
        request=request,
        central_event=AuditEvent.BUA_SETUP_UPDATED,
    )
    return grant


@transaction.atomic
def revoke_bu_user_access(
    *,
    bu: BusinessUnit,
    user,
    actor,
    comment: str = "",
    request=None,
) -> bool:
    _ensure_domain_admin_access(actor, bu.domain)
    deleted, _ = BusinessUnitUserAccess.objects.filter(business_unit=bu, user=user).delete()
    if deleted:
        record_bua_audit(
            entity_type=AuditEntityType.DATA_ACCESS,
            entity_id=str(bu.id),
            entity_code=bu.code,
            action_code="REVOKE_BU_ACCESS",
            action_description=f"Revoked direct access for {user.email} on {bu.code}",
            operator=actor,
            domain=bu.domain,
            previous_values={"user_id": str(user.id), "email": user.email, "business_unit_code": bu.code},
            comment=comment or f"Revoked direct user access for {user.email} on {bu.code}",
            request=request,
            central_event=AuditEvent.BUA_SETUP_UPDATED,
        )
    return bool(deleted)


# ── Exclusive Operation Locks ────────────────────────────────────────────────


def sweep_expired_operation_locks(domain: Domain | None = None) -> int:
    now = timezone.now()
    qs = BusinessUnitOperationLock.objects.filter(is_active=True, expires_at__lte=now)
    if domain is not None:
        qs = qs.filter(domain=domain)
    return qs.update(is_active=False, released_at=now)


@transaction.atomic
def acquire_operation_lock(
    *,
    bu: BusinessUnit,
    operation_type: str,
    actor,
    ttl_seconds: int = 900,
    session_key: str = "",
    notes: str = "",
    request=None,
) -> BusinessUnitOperationLock:
    _ensure_domain_admin_access(actor, bu.domain)
    sweep_expired_operation_locks(domain=bu.domain)

    ttl = max(30, min(86400, int(ttl_seconds or 900)))
    expires_at = timezone.now() + timedelta(seconds=ttl)

    existing = (
        BusinessUnitOperationLock.objects.select_for_update()
        .filter(business_unit=bu, is_active=True)
        .first()
    )
    if existing is not None:
        owner = existing.locked_by.email if existing.locked_by else "system"
        raise ConflictError(
            f"Business unit '{bu.code}' is locked by an active {existing.operation_type} operation ({owner})."
        )

    try:
        lock = BusinessUnitOperationLock.objects.create(
            domain=bu.domain,
            business_unit=bu,
            operation_type=operation_type,
            locked_by=actor if getattr(actor, "is_authenticated", False) else None,
            session_key=(session_key or "")[:64],
            expires_at=expires_at,
            is_active=True,
            notes=(notes or "")[:255],
        )
    except IntegrityError as exc:
        raise ConflictError(f"Business unit '{bu.code}' is already locked by another operation.") from exc

    record_bua_audit(
        entity_type=AuditEntityType.OPERATION_LOCK,
        entity_id=str(lock.id),
        entity_code=bu.code,
        action_code="ACQUIRE_LOCK",
        action_description=f"Acquired exclusive {operation_type} lock on {bu.code}",
        operator=actor,
        domain=bu.domain,
        new_values={"operation_type": operation_type, "expires_at": expires_at.isoformat(), "notes": lock.notes},
        comment=lock.notes or f"Exclusive {operation_type} lock acquired",
        request=request,
        central_event=AuditEvent.BUA_SETUP_UPDATED,
    )
    return lock


@transaction.atomic
def release_operation_lock(
    *,
    lock: BusinessUnitOperationLock,
    actor,
    comment: str = "",
    request=None,
) -> BusinessUnitOperationLock:
    _ensure_domain_admin_access(actor, lock.domain)
    if lock.is_active:
        lock.is_active = False
        lock.released_at = timezone.now()
        lock.save(update_fields=["is_active", "released_at"])
        code = lock.business_unit.code if lock.business_unit_id else lock.domain.code
        record_bua_audit(
            entity_type=AuditEntityType.OPERATION_LOCK,
            entity_id=str(lock.id),
            entity_code=code,
            action_code="RELEASE_LOCK",
            action_description=f"Released {lock.operation_type} lock on {code}",
            operator=actor,
            domain=lock.domain,
            new_values={"released_at": lock.released_at.isoformat()},
            comment=comment or f"Released {lock.operation_type} lock",
            request=request,
            central_event=AuditEvent.BUA_SETUP_UPDATED,
        )
    return lock


# ── SSC Configuration & Runtime Connectivity Verification ────────────────────


@transaction.atomic
def configure_and_verify_ssc(
    *,
    bu: BusinessUnit,
    action: str,
    ssc_active: bool | None = None,
    simulate_reachable: bool = True,
    actor,
    comment: str = "",
    request=None,
) -> BusinessUnit:
    """
    Strictly separate SSC configuration (`ssc_active`) from runtime connectivity verification
    (`ssc_connectivity_status` & `ssc_last_checked_at`).
    """
    _ensure_domain_admin_access(actor, bu.domain)
    locked_bu = BusinessUnit.objects.select_for_update().select_related("domain").get(pk=bu.pk)
    now = timezone.now()
    prev = {
        "ssc_active": locked_bu.ssc_active,
        "ssc_connectivity_status": locked_bu.ssc_connectivity_status,
    }

    if action == "configure" and ssc_active is not None:
        locked_bu.ssc_active = bool(ssc_active)
        if not locked_bu.ssc_active:
            locked_bu.ssc_connectivity_status = ConnectivityStatus.NOT_CONFIGURED
            locked_bu.ssc_last_checked_at = None
        else:
            locked_bu.ssc_connectivity_status = ConnectivityStatus.CONFIGURED_DISCONNECTED
        action_code = "SSC_CONFIG"
        desc = f"Updated SSC configuration for {locked_bu.code} (ssc_active={locked_bu.ssc_active})"
    elif action == "check":
        if not locked_bu.ssc_active:
            locked_bu.ssc_connectivity_status = ConnectivityStatus.NOT_CONFIGURED
            locked_bu.ssc_last_checked_at = now
        elif locked_bu.connection_status != ConnectionStatus.ONLINE or not simulate_reachable:
            locked_bu.ssc_connectivity_status = ConnectivityStatus.ERROR
            locked_bu.ssc_last_checked_at = now
        else:
            locked_bu.ssc_connectivity_status = ConnectivityStatus.CONNECTED
            locked_bu.ssc_last_checked_at = now
        action_code = "SSC_CONNECTIVITY_CHECK"
        desc = f"Verified SSC connectivity for {locked_bu.code}: {locked_bu.ssc_connectivity_status}"
    else:
        raise ValidationError({"action": "Action must be 'configure' or 'check'."})

    locked_bu.last_action_code = action_code
    locked_bu.last_action_at = now
    locked_bu.last_action_comment = comment or desc
    locked_bu.save()

    record_bua_audit(
        entity_type=AuditEntityType.SSC,
        entity_id=str(locked_bu.id),
        entity_code=locked_bu.code,
        action_code=action_code,
        action_description=desc,
        operator=actor,
        domain=locked_bu.domain,
        previous_values=prev,
        new_values={
            "ssc_active": locked_bu.ssc_active,
            "ssc_connectivity_status": locked_bu.ssc_connectivity_status,
            "ssc_last_checked_at": locked_bu.ssc_last_checked_at.isoformat() if locked_bu.ssc_last_checked_at else None,
        },
        comment=comment or desc,
        request=request,
        central_event=AuditEvent.BUA_SETUP_UPDATED,
    )
    return locked_bu


# ── Operational ERP Module Enforcement Guard ─────────────────────────────────


def evaluate_user_bu_access(user, bu: BusinessUnit, *, write: bool = False) -> dict:
    """
    Evaluate whether `user` can access `bu` in operational financial modules (GL, AP, AR, etc.).
    Returns diagnostic decision `{allowed, read_only, reasons, via}` without raising.
    """
    sweep_expired_operation_locks(domain=bu.domain)
    reasons: list[str] = []
    via: list[str] = []

    if not user or not user.is_authenticated:
        return {"allowed": False, "read_only": True, "reasons": ["Authentication required."], "via": []}

    role = normalized_role(user)
    if role not in READ_ROLES:
        return {"allowed": False, "read_only": True, "reasons": ["User role has no ERP business unit access."], "via": []}

    if not is_platform_admin(user) and getattr(user, "organization_id", None) != bu.domain.organization_id:
        return {
            "allowed": False,
            "read_only": True,
            "reasons": ["Tenant isolation blocked cross-organization access."],
            "via": [],
        }

    # Live / Online / Ready operational gates
    if not bu.is_live_environment:
        reasons.append(
            f"Business unit '{bu.code}' belongs to a {bu.group.get_group_type_display()} group and is isolated from operational ERP modules."
        )
    if bu.connection_status != ConnectionStatus.ONLINE:
        reasons.append(
            f"Business unit '{bu.code}' connection status is {bu.get_connection_status_display()} (must be Online)."
        )
    if bu.setup_status != SetupStatus.READY:
        reasons.append(
            f"Business unit '{bu.code}' setup status is {bu.get_setup_status_display()} (must be Ready)."
        )

    active_lock = BusinessUnitOperationLock.objects.filter(business_unit=bu, is_active=True).first()
    if active_lock is not None:
        reasons.append(
            f"Business unit '{bu.code}' is locked by an active {active_lock.operation_type} operation."
        )

    read_only = role == Role.AUDITOR
    if role in ADMIN_ROLES:
        via.append(f"role:{role}")
    else:
        in_scope = scope_business_units_for_user(user, domain=bu.domain).filter(pk=bu.pk).exists()
        if not in_scope:
            reasons.append(
                "User lacks membership in the assigned Data Access Group or explicit per-BU access grant."
            )
        else:
            direct = BusinessUnitUserAccess.objects.filter(business_unit=bu, user=user).first()
            if direct is not None:
                via.append("direct_grant_readonly" if direct.read_only else "direct_grant")
            if (
                bu.data_access_group_id
                and bu.data_access_group.is_active
                and DataAccessGroupMember.objects.filter(data_access_group=bu.data_access_group, user=user).exists()
            ):
                via.append(f"data_access_group:{bu.data_access_group.code}")
                # Membership in an active DAG grants operational write access for non-auditors unless restricted by read_only-only direct grant
                if role != Role.AUDITOR:
                    read_only = False
            elif direct is not None:
                read_only = read_only or direct.read_only

    if write and read_only:
        reasons.append("User holds read-only authorization on this business unit; write operations are denied.")

    if bu.archive_designation == ArchiveDesignation.ARCHIVE or hasattr(bu, "archive_source_config"):
        read_only = True
        if write:
            reasons.append(
                f"Business unit '{bu.code}' is an Archive Business Unit; ordinary operational writes are prohibited (use Delete Only inside BUA Archiving)."
            )

    return {
        "allowed": len(reasons) == 0,
        "read_only": read_only,
        "reasons": reasons,
        "via": via,
    }


def authorize_operational_module_access(
    user,
    bu: BusinessUnit,
    *,
    write: bool = False,
    module_name: str = "ERP",
    request=None,
) -> dict:
    """
    Enforce Phase 6 runtime authorization for operational ERP modules (GL, AP, AR, etc.).
    Raises ConflictError (409) when blocked exclusively by an operation lock, or PermissionDenied (403)
    when blocked by tenant, role, Store isolation, connection status, setup readiness, or Data Access Group.
    """
    decision = evaluate_user_bu_access(user, bu, write=write)
    if not decision["allowed"]:
        if (
            len(decision["reasons"]) == 1
            and "is locked by an active" in decision["reasons"][0]
        ):
            raise ConflictError(decision["reasons"][0])
        raise PermissionDenied(" ".join(decision["reasons"]))

    if is_platform_admin(user) and getattr(user, "organization_id", None) != bu.domain.organization_id:
        record_bua_audit(
            entity_type=AuditEntityType.DATA_ACCESS,
            entity_id=str(bu.id),
            entity_code=bu.code,
            action_code="CROSS_ORG_MODULE_ACCESS",
            action_description=f"Platform admin cross-organization {module_name} access on {bu.code}",
            operator=user,
            domain=bu.domain,
            new_values={"module": module_name, "write": write},
            request=request,
            central_event=AuditEvent.BUA_CROSS_ORG_ACCESS,
        )
    return decision
