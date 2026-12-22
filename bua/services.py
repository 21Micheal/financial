"""
bua/services.py

Reusable backend services for Business Unit Administration:
  - Organization Domain resolution
  - Stale session sweeping & distinct active operator counting
  - Connection heartbeat & controlled disconnect
  - Status lifecycle transitions (Online / Going Offline / Offline)
  - Immutable BUA audit logging with cross-organization tracking
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from audit.models import AuditEvent, AuditLog
from licensing.models import ClientOrganization

from .models import (
    AccountReference,
    ArchiveDesignation,
    AuditEntityType,
    AuditResult,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitConfig,
    BusinessUnitGroup,
    ConnectionStatus,
    ConnectivityStatus,
    DataAccessGroup,
    DateFormatChoice,
    Domain,
    FinancialCalendar,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
    MonthFormatChoice,
    OperatorSession,
    SessionScope,
    SetupStatus,
    evaluate_payment_drive,
    normalize_bu_code,
    validate_bu_code,
)
from .permissions import is_platform_admin, scope_business_units_for_user, scope_domains_for_user


class ConflictError(Exception):
    """Raised when an operation conflicts with uniqueness, capacity, or transaction safeguards."""

    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ConnectionBlockedError(Exception):
    """Raised when a connection attempt targets an Offline or Going Offline entity."""

    def __init__(self, message: str, status_code: int = 423):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ActiveOperatorsBlockingOfflineError(Exception):
    """Raised when taking an entity straight to Offline while operators are still connected."""

    def __init__(self, active_count: int):
        self.active_count = active_count
        super().__init__(
            f"{active_count} active operator(s) still connected. Use Going Offline or force disconnect."
        )


def get_session_idle_timeout_seconds() -> int:
    return int(getattr(settings, "BUA_SESSION_IDLE_TIMEOUT_SECONDS", 300))


def _client_meta(request) -> tuple[str | None, str]:
    if not request:
        return None, ""
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")
    ua = (request.META.get("HTTP_USER_AGENT") or "")[:500]
    return ip or None, ua


def get_or_create_domain_for_organization(organization: ClientOrganization) -> Domain:
    domain, _ = Domain.objects.get_or_create(
        organization=organization,
        defaults={
            "code": "DOMAIN",
            "name": f"{organization.name} Domain",
            "last_action_code": "PROVISION",
            "last_action_at": timezone.now(),
            "last_action_comment": "Root Domain for organization",
        },
    )
    return domain


def record_bua_audit(
    *,
    entity_type: str,
    entity_id: str,
    entity_code: str,
    action_code: str,
    action_description: str,
    operator=None,
    domain: Domain | None = None,
    organization: ClientOrganization | None = None,
    previous_values: dict | None = None,
    new_values: dict | None = None,
    comment: str = "",
    result: str = AuditResult.SUCCESS,
    request=None,
    central_event: str | None = None,
    group_code_snapshot: str = "",
    target_group_code: str = "",
    target_bu_code: str = "",
    source_environment: str = "",
    target_environment: str = "",
    post_action_status: str = "",
    operation_job_id=None,
    operator_email_override: str = "",
) -> BUAAuditLog:
    """Create an immutable BUA audit record and optionally mirror to central AuditLog."""
    if organization is None and domain is not None:
        organization = domain.organization

    is_cross_org = bool(
        operator
        and getattr(operator, "is_authenticated", False)
        and organization is not None
        and getattr(operator, "organization_id", None) != organization.id
    )
    ip_address, user_agent = _client_meta(request)

    entry = BUAAuditLog.objects.create(
        organization=organization,
        domain=domain,
        entity_type=entity_type,
        entity_id=str(entity_id),
        entity_code=entity_code,
        action_code=action_code,
        action_description=action_description,
        operator=operator if getattr(operator, "is_authenticated", False) else None,
        operator_email=operator_email_override or getattr(operator, "email", "") or "",
        previous_values=previous_values or {},
        new_values=new_values or {},
        comment=comment or "",
        result=result,
        is_cross_organization=is_cross_org,
        group_code_snapshot=(group_code_snapshot or "")[:32],
        target_group_code=(target_group_code or "")[:32],
        target_bu_code=(target_bu_code or "")[:3],
        source_environment=(source_environment or "")[:80],
        target_environment=(target_environment or "")[:80],
        post_action_status=(post_action_status or "")[:24],
        operation_job_id=operation_job_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )

    if central_event:
        AuditLog.objects.create(
            event=central_event,
            actor=operator if getattr(operator, "is_authenticated", False) else None,
            object_type=f"bua.{entity_type}",
            object_id=str(entity_id)[:40],
            object_repr=f"{entity_type}:{entity_code}"[:255],
            changes={
                "action_code": action_code,
                "result": result,
                "organization_id": str(organization.id) if organization else None,
                "is_cross_organization": is_cross_org,
                "comment": comment,
                "previous": previous_values or {},
                "new": new_values or {},
            },
            ip_address=ip_address,
            user_agent=user_agent,
        )
    return entry


def sweep_stale_sessions(domain: Domain | None = None) -> int:
    """Expire stale sessions whose heartbeat exceeded idle timeout and finalize Going Offline."""
    cutoff = timezone.now() - timedelta(seconds=get_session_idle_timeout_seconds())
    stale_qs = OperatorSession.objects.filter(is_active=True, last_heartbeat_at__lt=cutoff)
    if domain is not None:
        stale_qs = stale_qs.filter(domain=domain)

    affected_bu_ids = list(
        stale_qs.filter(business_unit_id__isnull=False)
        .values_list("business_unit_id", flat=True)
        .distinct()
    )
    affected_group_ids = list(
        stale_qs.filter(group_id__isnull=False)
        .values_list("group_id", flat=True)
        .distinct()
    )
    affected_domain_ids = list(
        stale_qs.values_list("domain_id", flat=True).distinct()
    )

    now = timezone.now()
    closed_count = stale_qs.update(
        is_active=False,
        ended_at=now,
        end_reason="STALE_TIMEOUT",
    )

    if closed_count:
        _finalize_drained_going_offline(
            domain_ids=affected_domain_ids,
            group_ids=affected_group_ids,
            bu_ids=affected_bu_ids,
            reason="All active operators disconnected (stale session timeout)",
        )
    return closed_count


def _finalize_drained_going_offline(
    *,
    domain_ids: Iterable = (),
    group_ids: Iterable = (),
    bu_ids: Iterable = (),
    reason: str = "All active operators disconnected",
) -> None:
    """Transition GOING_OFFLINE entities to OFFLINE once active operator count reaches zero."""
    now = timezone.now()
    cutoff = now - timedelta(seconds=get_session_idle_timeout_seconds())

    for bu in BusinessUnit.objects.filter(
        id__in=list(bu_ids),
        connection_status=ConnectionStatus.GOING_OFFLINE,
    ).select_related("domain", "domain__organization"):
        has_active = OperatorSession.objects.filter(
            business_unit_id=bu.id,
            is_active=True,
            last_heartbeat_at__gte=cutoff,
        ).exists()
        if not has_active:
            from .services_lifecycle import SSCDisconnectAdapter

            SSCDisconnectAdapter().suspend(bu, actor=None, comment=reason)
            bu.connection_status = ConnectionStatus.OFFLINE
            bu.last_action_code = "AUTO_OFFLINE"
            bu.last_action_at = now
            bu.last_action_comment = reason
            bu.save(update_fields=["connection_status", "last_action_code", "last_action_at", "last_action_comment", "updated_at"])
            record_bua_audit(
                entity_type=AuditEntityType.BUSINESS_UNIT,
                entity_id=str(bu.id),
                entity_code=bu.code,
                action_code="AUTO_OFFLINE",
                action_description="Controlled shutdown completed (Going Offline -> Offline)",
                domain=bu.domain,
                previous_values={"connection_status": ConnectionStatus.GOING_OFFLINE},
                new_values={"connection_status": ConnectionStatus.OFFLINE},
                comment=reason,
                central_event=AuditEvent.BUA_STATUS_CHANGED,
            )

    for grp in BusinessUnitGroup.objects.filter(
        id__in=list(group_ids),
        connection_status=ConnectionStatus.GOING_OFFLINE,
    ).select_related("domain", "domain__organization"):
        has_active = OperatorSession.objects.filter(
            group_id=grp.id,
            is_active=True,
            last_heartbeat_at__gte=cutoff,
        ).exists()
        if not has_active:
            grp.connection_status = ConnectionStatus.OFFLINE
            grp.last_action_code = "AUTO_OFFLINE"
            grp.last_action_at = now
            grp.last_action_comment = reason
            grp.save(update_fields=["connection_status", "last_action_code", "last_action_at", "last_action_comment", "updated_at"])
            record_bua_audit(
                entity_type=AuditEntityType.GROUP,
                entity_id=str(grp.id),
                entity_code=grp.code,
                action_code="AUTO_OFFLINE",
                action_description="Group shutdown completed (Going Offline -> Offline)",
                domain=grp.domain,
                previous_values={"connection_status": ConnectionStatus.GOING_OFFLINE},
                new_values={"connection_status": ConnectionStatus.OFFLINE},
                comment=reason,
                central_event=AuditEvent.BUA_STATUS_CHANGED,
            )

    for dom in Domain.objects.filter(
        id__in=list(domain_ids),
        connection_status=ConnectionStatus.GOING_OFFLINE,
    ).select_related("organization"):
        has_active = OperatorSession.objects.filter(
            domain_id=dom.id,
            is_active=True,
            last_heartbeat_at__gte=cutoff,
        ).exists()
        if not has_active:
            dom.connection_status = ConnectionStatus.OFFLINE
            dom.last_action_code = "AUTO_OFFLINE"
            dom.last_action_at = now
            dom.last_action_comment = reason
            dom.save(update_fields=["connection_status", "last_action_code", "last_action_at", "last_action_comment", "updated_at"])
            record_bua_audit(
                entity_type=AuditEntityType.DOMAIN,
                entity_id=str(dom.id),
                entity_code=dom.code,
                action_code="AUTO_OFFLINE",
                action_description="Domain shutdown completed (Going Offline -> Offline)",
                domain=dom,
                previous_values={"connection_status": ConnectionStatus.GOING_OFFLINE},
                new_values={"connection_status": ConnectionStatus.OFFLINE},
                comment=reason,
                central_event=AuditEvent.BUA_STATUS_CHANGED,
            )


def get_active_operator_counts(
    *,
    domain_ids: list,
    group_ids: list,
    bu_ids: list,
) -> tuple[dict, dict, dict]:
    """
    Compute distinct active operator counts in 3 bulk aggregate queries (zero N+1).

    An operator connected to multiple BUs in a group is counted once at the Group
    and once at the Domain, never summed across BUs.
    """
    cutoff = timezone.now() - timedelta(seconds=get_session_idle_timeout_seconds())
    base_qs = OperatorSession.objects.filter(is_active=True, last_heartbeat_at__gte=cutoff)

    domain_counts = {}
    if domain_ids:
        rows = (
            base_qs.filter(domain_id__in=domain_ids)
            .values("domain_id")
            .annotate(cnt=Count("user_id", distinct=True))
        )
        domain_counts = {row["domain_id"]: row["cnt"] for row in rows}

    group_counts = {}
    if group_ids:
        rows = (
            base_qs.filter(group_id__in=group_ids)
            .values("group_id")
            .annotate(cnt=Count("user_id", distinct=True))
        )
        group_counts = {row["group_id"]: row["cnt"] for row in rows}

    bu_counts = {}
    if bu_ids:
        rows = (
            base_qs.filter(business_unit_id__in=bu_ids)
            .values("business_unit_id")
            .annotate(cnt=Count("user_id", distinct=True))
        )
        bu_counts = {row["business_unit_id"]: row["cnt"] for row in rows}

    return domain_counts, group_counts, bu_counts


@transaction.atomic
def heartbeat_operator_session(
    *,
    user,
    session_key: str,
    domain: Domain,
    business_unit: BusinessUnit | None = None,
) -> OperatorSession:
    """Register or refresh an active operator session; reject Offline / Going Offline entities."""
    sweep_stale_sessions(domain=domain)

    # Verify tenant/BU authorization
    if not scope_domains_for_user(user, organization_id=domain.organization_id).exists():
        raise PermissionDenied("You are not authorized for this organization's Domain.")

    if domain.connection_status != ConnectionStatus.ONLINE:
        raise ConnectionBlockedError(
            f"Domain '{domain.name}' is currently {domain.get_connection_status_display()} and rejects new connections."
        )

    if business_unit is not None:
        if business_unit.domain_id != domain.id:
            raise ValidationError("Business unit does not belong to the specified Domain.")
        if not scope_business_units_for_user(user, domain=domain).filter(pk=business_unit.pk).exists():
            raise PermissionDenied("You are not authorized to connect to this business unit.")

        group = business_unit.group
        existing = OperatorSession.objects.filter(
            user=user,
            business_unit=business_unit,
            session_key=session_key,
            is_active=True,
        ).first()
        if existing and business_unit.connection_status == ConnectionStatus.GOING_OFFLINE and group.connection_status != ConnectionStatus.OFFLINE:
            # Allow existing session to poll while draining so it can display disconnection warning & finish cleanly
            existing.last_heartbeat_at = timezone.now()
            existing.save(update_fields=["last_heartbeat_at"])
            return existing

        if group.connection_status != ConnectionStatus.ONLINE:
            raise ConnectionBlockedError(
                f"Business unit group '{group.name}' is {group.get_connection_status_display()} and rejects new connections."
            )
        if business_unit.connection_status != ConnectionStatus.ONLINE:
            raise ConnectionBlockedError(
                f"Business unit '{business_unit.code}' is {business_unit.get_connection_status_display()} and rejects new connections."
            )

        if existing:
            existing.last_heartbeat_at = timezone.now()
            existing.save(update_fields=["last_heartbeat_at"])
            return existing

        return OperatorSession.objects.create(
            user=user,
            domain=domain,
            group=group,
            business_unit=business_unit,
            session_scope=SessionScope.BUSINESS_UNIT,
            session_key=session_key,
            last_heartbeat_at=timezone.now(),
        )

    existing = OperatorSession.objects.filter(
        user=user,
        domain=domain,
        business_unit__isnull=True,
        session_key=session_key,
        is_active=True,
    ).first()
    if existing:
        existing.last_heartbeat_at = timezone.now()
        existing.save(update_fields=["last_heartbeat_at"])
        return existing

    return OperatorSession.objects.create(
        user=user,
        domain=domain,
        business_unit=None,
        session_scope=SessionScope.BUA,
        session_key=session_key,
        last_heartbeat_at=timezone.now(),
    )


@transaction.atomic
def disconnect_operator_session(
    *,
    user,
    session_key: str,
    domain: Domain | None = None,
    business_unit: BusinessUnit | None = None,
) -> int:
    """Close active operator session(s) and finalize any drained GOING_OFFLINE entities."""
    qs = OperatorSession.objects.filter(user=user, session_key=session_key, is_active=True)
    if domain is not None:
        qs = qs.filter(domain=domain)
    if business_unit is not None:
        qs = qs.filter(business_unit=business_unit)

    bu_ids = list(qs.filter(business_unit_id__isnull=False).values_list("business_unit_id", flat=True).distinct())
    group_ids = list(qs.filter(group_id__isnull=False).values_list("group_id", flat=True).distinct())
    domain_ids = list(qs.values_list("domain_id", flat=True).distinct())

    now = timezone.now()
    closed = qs.update(is_active=False, ended_at=now, end_reason="DISCONNECT")
    if closed:
        _finalize_drained_going_offline(
            domain_ids=domain_ids,
            group_ids=group_ids,
            bu_ids=bu_ids,
            reason="All active operators disconnected",
        )
    return closed


@transaction.atomic
def transition_connection_status(
    *,
    entity,
    entity_type: str,
    target_status: str,
    actor,
    comment: str = "",
    force_disconnect: bool = False,
    request=None,
):
    """Transition Domain, BusinessUnitGroup, or BusinessUnit between ONLINE, GOING_OFFLINE, and OFFLINE."""
    if target_status not in ConnectionStatus.values:
        raise ValidationError({"status": f"Invalid status '{target_status}'."})

    if entity_type == AuditEntityType.DOMAIN:
        if target_status != ConnectionStatus.ONLINE:
            raise ValidationError(
                {"status": "Domain is the root shared environment and cannot be taken Offline or Going Offline."}
            )
        domain = entity
        entity_code = entity.code
        active_qs = OperatorSession.objects.filter(domain=entity, is_active=True)
    elif entity_type == AuditEntityType.GROUP:
        domain = entity.domain
        entity_code = entity.code
        active_qs = OperatorSession.objects.filter(group=entity, is_active=True)
    elif entity_type == AuditEntityType.BUSINESS_UNIT:
        domain = entity.domain
        entity_code = entity.code
        active_qs = OperatorSession.objects.filter(business_unit=entity, is_active=True)
    else:
        raise ValidationError({"entity_type": "Unsupported entity type."})

    # Explicit cross-org guard
    if not is_platform_admin(actor) and getattr(actor, "organization_id", None) != domain.organization_id:
        raise PermissionDenied("Cannot alter status outside your organization.")

    sweep_stale_sessions(domain=domain)
    cutoff = timezone.now() - timedelta(seconds=get_session_idle_timeout_seconds())
    active_qs = active_qs.filter(last_heartbeat_at__gte=cutoff)
    active_operator_count = active_qs.values("user_id").distinct().count()

    prev_status = entity.connection_status
    now = timezone.now()
    resolved_status = target_status
    action_code = f"STATUS_{target_status}"

    if target_status == ConnectionStatus.GOING_OFFLINE and active_operator_count == 0:
        # Controlled shutdown completes immediately when nobody is connected
        resolved_status = ConnectionStatus.OFFLINE
        action_code = "STATUS_OFFLINE"
    elif target_status == ConnectionStatus.OFFLINE and active_operator_count > 0:
        if not force_disconnect:
            raise ActiveOperatorsBlockingOfflineError(active_operator_count)
        active_qs.update(is_active=False, ended_at=now, end_reason="FORCE_OFFLINE")
        action_code = "FORCE_OFFLINE"

    entity.connection_status = resolved_status
    entity.last_action_code = action_code
    entity.last_action_at = now
    entity.last_action_comment = comment or f"Status changed from {prev_status} to {resolved_status}"
    entity.save(
        update_fields=[
            "connection_status",
            "last_action_code",
            "last_action_at",
            "last_action_comment",
            "updated_at",
        ]
    )

    record_bua_audit(
        entity_type=entity_type,
        entity_id=str(entity.id),
        entity_code=entity_code,
        action_code=action_code,
        action_description=f"Status changed from {prev_status} to {resolved_status}",
        operator=actor,
        domain=domain,
        previous_values={"connection_status": prev_status, "active_operators": active_operator_count},
        new_values={"connection_status": resolved_status, "force_disconnect": force_disconnect},
        comment=entity.last_action_comment,
        request=request,
        central_event=AuditEvent.BUA_STATUS_CHANGED,
    )
    return entity


# ── Phase 2: Creation, Amendment, and Controlled Copying ─────────────────────


def _ensure_domain_admin_access(actor, domain: Domain) -> None:
    if not is_platform_admin(actor) and getattr(actor, "organization_id", None) != domain.organization_id:
        raise PermissionDenied("You cannot administer Business Unit entities outside your organization.")


@transaction.atomic
def create_business_unit_group(
    *,
    domain: Domain,
    code: str,
    name: str,
    group_type: str,
    actor,
    language_code: str = "en-GB",
    language_description: str = "English",
    ssc_active: bool = False,
    connection_status: str | None = None,
    comment: str = "",
    request=None,
) -> BusinessUnitGroup:
    """Create a Live, Store, or Packed Store Business Unit Group within a Domain."""
    _ensure_domain_admin_access(actor, domain)

    norm_code = (code or "").strip().upper()
    norm_name = (name or "").strip()
    if not norm_code:
        raise ValidationError({"code": "Group code is required."})
    if not norm_name:
        raise ValidationError({"name": "Group name is required."})
    if group_type not in GroupType.values:
        raise ValidationError({"group_type": f"Invalid group type. Choose from: {', '.join(GroupType.values)}."})

    if BusinessUnitGroup.objects.filter(domain=domain, code=norm_code).exists():
        raise ConflictError(f"A group with code '{norm_code}' already exists in this Domain.")
    if BusinessUnitGroup.objects.filter(domain=domain, name=norm_name).exists():
        raise ConflictError(f"A group named '{norm_name}' already exists in this Domain.")

    default_status = ConnectionStatus.ONLINE if group_type == GroupType.LIVE else ConnectionStatus.OFFLINE
    resolved_status = connection_status or default_status
    if resolved_status not in ConnectionStatus.values:
        raise ValidationError({"connection_status": "Invalid connection status."})

    now = timezone.now()
    snapshot = domain.build_snapshot() if group_type == GroupType.PACKED_STORE else {}
    action_comment = comment.strip() or f"Created {group_type} group {norm_code}"

    group = BusinessUnitGroup.objects.create(
        domain=domain,
        code=norm_code,
        name=norm_name,
        group_type=group_type,
        connection_status=resolved_status,
        domain_snapshot=snapshot,
        snapshot_captured_at=now if group_type == GroupType.PACKED_STORE else None,
        ssc_active=bool(ssc_active),
        language_code=language_code or "en-GB",
        language_description=language_description or "English",
        last_action_code="CREATE_GROUP",
        last_action_at=now,
        last_action_comment=action_comment,
        created_by=actor,
    )

    record_bua_audit(
        entity_type=AuditEntityType.GROUP,
        entity_id=str(group.id),
        entity_code=group.code,
        action_code="CREATE_GROUP",
        action_description=f"Created {group.get_group_type_display()} group '{group.name}'",
        operator=actor,
        domain=domain,
        new_values={
            "code": group.code,
            "name": group.name,
            "group_type": group.group_type,
            "connection_status": group.connection_status,
            "ssc_active": group.ssc_active,
        },
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_GROUP_CREATED,
    )
    return group


@transaction.atomic
def amend_business_unit_group(
    *,
    group: BusinessUnitGroup,
    actor,
    data: dict,
    comment: str = "",
    request=None,
) -> BusinessUnitGroup:
    """Amend a Business Unit Group with safeguards for posted transactions and Live uniqueness."""
    _ensure_domain_admin_access(actor, group.domain)
    locked_group = BusinessUnitGroup.objects.select_for_update().get(pk=group.pk)

    prev = {
        "name": locked_group.name,
        "group_type": locked_group.group_type,
        "language_code": locked_group.language_code,
        "language_description": locked_group.language_description,
        "ssc_active": locked_group.ssc_active,
    }

    if "code" in data and (data["code"] or "").strip().upper() != locked_group.code:
        raise ValidationError({"code": "Business unit group code cannot be changed after creation."})

    if "name" in data:
        new_name = (data["name"] or "").strip()
        if not new_name:
            raise ValidationError({"name": "Group name cannot be blank."})
        if (
            new_name != locked_group.name
            and BusinessUnitGroup.objects.filter(domain=locked_group.domain, name=new_name)
            .exclude(pk=locked_group.pk)
            .exists()
        ):
            raise ConflictError(f"A group named '{new_name}' already exists in this Domain.")
        locked_group.name = new_name

    new_type = data.get("group_type", locked_group.group_type)
    if new_type != locked_group.group_type:
        if new_type not in GroupType.values:
            raise ValidationError({"group_type": "Invalid group type."})
        child_units = list(locked_group.business_units.all())
        if any(u.has_posted_transactions for u in child_units):
            raise ConflictError(
                "Cannot change group type when one or more business units contain posted transactions."
            )
        if new_type == GroupType.LIVE:
            # Check for collisions with existing LIVE BUs in the same Domain
            child_codes = [u.code for u in child_units]
            if child_codes:
                collisions = list(
                    BusinessUnit.objects.filter(
                        domain=locked_group.domain,
                        is_live_environment=True,
                        code__in=child_codes,
                    )
                    .exclude(group=locked_group)
                    .values_list("code", flat=True)
                )
                if collisions:
                    raise ConflictError(
                        f"Cannot convert group to Live: code(s) {', '.join(collisions)} already exist in Live."
                    )
        locked_group.group_type = new_type
        if new_type == GroupType.PACKED_STORE:
            locked_group.domain_snapshot = locked_group.domain.build_snapshot()
            locked_group.snapshot_captured_at = timezone.now()

        # Sync child BU environment flags & isolate non-Live groups offline
        is_live = new_type == GroupType.LIVE
        for u in child_units:
            u.is_live_environment = is_live
            if not is_live:
                u.connection_status = ConnectionStatus.OFFLINE
            u.save(update_fields=["is_live_environment", "connection_status", "updated_at"])

    if "language_code" in data:
        locked_group.language_code = (data["language_code"] or "en-GB").strip()
    if "language_description" in data:
        locked_group.language_description = (data["language_description"] or "English").strip()
    if "ssc_active" in data:
        locked_group.ssc_active = bool(data["ssc_active"])

    now = timezone.now()
    action_comment = comment.strip() or f"Amended group {locked_group.code}"
    locked_group.last_action_code = "AMEND_GROUP"
    locked_group.last_action_at = now
    locked_group.last_action_comment = action_comment
    locked_group.save()

    new_vals = {
        "name": locked_group.name,
        "group_type": locked_group.group_type,
        "language_code": locked_group.language_code,
        "language_description": locked_group.language_description,
        "ssc_active": locked_group.ssc_active,
    }
    record_bua_audit(
        entity_type=AuditEntityType.GROUP,
        entity_id=str(locked_group.id),
        entity_code=locked_group.code,
        action_code="AMEND_GROUP",
        action_description=f"Amended Business Unit Group '{locked_group.name}'",
        operator=actor,
        domain=locked_group.domain,
        previous_values=prev,
        new_values=new_vals,
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_GROUP_AMENDED,
    )
    return locked_group


def _validate_bu_placement(*, domain: Domain, group: BusinessUnitGroup, code: str, exclude_bu_id=None) -> None:
    """Validate 100-unit capacity, group uniqueness, and Live uniqueness inside locked transaction."""
    existing_count = BusinessUnit.objects.filter(group=group).exclude(pk=exclude_bu_id).count()
    if existing_count >= MAX_BUSINESS_UNITS_PER_GROUP:
        raise ConflictError(
            f"Business unit group '{group.name}' has reached the maximum limit of {MAX_BUSINESS_UNITS_PER_GROUP} business units."
        )

    if BusinessUnit.objects.filter(group=group, code=code).exclude(pk=exclude_bu_id).exists():
        raise ConflictError(
            f"Business unit code '{code}' already exists in group '{group.name}'. Existing records cannot be overwritten."
        )

    if group.group_type == GroupType.LIVE:
        if (
            BusinessUnit.objects.filter(
                domain=domain,
                is_live_environment=True,
                code=code,
            )
            .exclude(pk=exclude_bu_id)
            .exists()
        ):
            raise ConflictError(
                f"Business unit code '{code}' already exists in the Live environment of this Domain."
            )


@transaction.atomic
def create_business_unit(
    *,
    group: BusinessUnitGroup,
    code: str,
    name: str,
    description: str = "",
    actor,
    language_code: str = "en-GB",
    language_description: str = "English",
    ssc_active: bool = False,
    comment: str = "",
    request=None,
) -> BusinessUnit:
    """Create a Business Unit in DRAFT / OFFLINE state ready to enter Business Unit Setup."""
    _ensure_domain_admin_access(actor, group.domain)
    locked_group = BusinessUnitGroup.objects.select_for_update().select_related("domain").get(pk=group.pk)
    domain = locked_group.domain

    validated_code = validate_bu_code(code)
    resolved_description = (description or "").strip()
    resolved_name = (name or "").strip() or resolved_description[:150]
    if not resolved_name:
        raise ValidationError({"name": "Business unit name or description is required."})

    _validate_bu_placement(domain=domain, group=locked_group, code=validated_code)

    now = timezone.now()
    action_comment = comment.strip() or f"Created business unit {validated_code} (Draft setup)"

    bu = BusinessUnit.objects.create(
        domain=domain,
        group=locked_group,
        code=validated_code,
        name=resolved_name,
        description=resolved_description or resolved_name,
        is_live_environment=(locked_group.group_type == GroupType.LIVE),
        connection_status=ConnectionStatus.OFFLINE,
        setup_status=SetupStatus.DRAFT,
        ssc_active=bool(ssc_active),
        language_code=language_code or "en-GB",
        language_description=language_description or "English",
        last_action_code="CREATE_BU",
        last_action_at=now,
        last_action_comment=action_comment,
        created_by=actor,
    )

    record_bua_audit(
        entity_type=AuditEntityType.BUSINESS_UNIT,
        entity_id=str(bu.id),
        entity_code=bu.code,
        action_code="CREATE_BU",
        action_description=f"Created business unit {bu.code} ({bu.name}) in group '{locked_group.name}'",
        operator=actor,
        domain=domain,
        new_values={
            "code": bu.code,
            "name": bu.name,
            "description": bu.description,
            "group_id": str(locked_group.id),
            "group_type": locked_group.group_type,
            "setup_status": bu.setup_status,
            "connection_status": bu.connection_status,
        },
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_UNIT_CREATED,
    )
    return bu


@transaction.atomic
def amend_business_unit(
    *,
    bu: BusinessUnit,
    actor,
    data: dict,
    comment: str = "",
    request=None,
) -> BusinessUnit:
    """Amend a Business Unit with code immutability, transaction safeguards, and audit logging."""
    _ensure_domain_admin_access(actor, bu.domain)
    locked_bu = BusinessUnit.objects.select_for_update().select_related("group", "domain").get(pk=bu.pk)

    if "code" in data and normalize_bu_code(data["code"]) != locked_bu.code:
        raise ValidationError({"code": "Business unit code is immutable after creation."})

    if "setup_status" in data and data["setup_status"] == SetupStatus.READY and locked_bu.setup_status != SetupStatus.READY:
        raise ValidationError(
            {
                "setup_status": (
                    "Business units cannot be marked Ready directly from Phase 2 Header amendment; "
                    "complete Business Unit Setup & Readiness checks."
                )
            }
        )

    prev = {
        "name": locked_bu.name,
        "description": locked_bu.description,
        "group_id": str(locked_bu.group_id),
        "language_code": locked_bu.language_code,
        "language_description": locked_bu.language_description,
        "ssc_active": locked_bu.ssc_active,
        "setup_status": locked_bu.setup_status,
    }

    if "group_id" in data and str(data["group_id"]) != str(locked_bu.group_id):
        dest_group = (
            BusinessUnitGroup.objects.select_for_update()
            .filter(id=data["group_id"], domain=locked_bu.domain)
            .first()
        )
        if dest_group is None:
            raise ValidationError({"group_id": "Destination group must belong to the same Domain."})
        if locked_bu.has_posted_transactions and dest_group.group_type != locked_bu.group.group_type:
            raise ConflictError(
                "Cannot move a business unit with posted financial/operational transactions to a different group type."
            )
        _validate_bu_placement(
            domain=locked_bu.domain,
            group=dest_group,
            code=locked_bu.code,
            exclude_bu_id=locked_bu.id,
        )
        locked_bu.group = dest_group
        locked_bu.is_live_environment = dest_group.group_type == GroupType.LIVE
        if not locked_bu.is_live_environment:
            locked_bu.connection_status = ConnectionStatus.OFFLINE

    if "name" in data:
        new_name = (data["name"] or "").strip()
        if not new_name:
            raise ValidationError({"name": "Business unit name cannot be blank."})
        locked_bu.name = new_name

    if "description" in data:
        locked_bu.description = (data["description"] or "").strip()
    if "language_code" in data:
        locked_bu.language_code = (data["language_code"] or "en-GB").strip()
    if "language_description" in data:
        locked_bu.language_description = (data["language_description"] or "English").strip()
    if "ssc_active" in data:
        locked_bu.ssc_active = bool(data["ssc_active"])
    if "setup_status" in data and data["setup_status"] in (SetupStatus.DRAFT, SetupStatus.INCOMPLETE):
        locked_bu.setup_status = data["setup_status"]

    now = timezone.now()
    action_comment = comment.strip() or f"Amended business unit {locked_bu.code}"
    locked_bu.last_action_code = "AMEND_BU"
    locked_bu.last_action_at = now
    locked_bu.last_action_comment = action_comment
    locked_bu.save()

    new_vals = {
        "name": locked_bu.name,
        "description": locked_bu.description,
        "group_id": str(locked_bu.group_id),
        "language_code": locked_bu.language_code,
        "language_description": locked_bu.language_description,
        "ssc_active": locked_bu.ssc_active,
        "setup_status": locked_bu.setup_status,
    }
    record_bua_audit(
        entity_type=AuditEntityType.BUSINESS_UNIT,
        entity_id=str(locked_bu.id),
        entity_code=locked_bu.code,
        action_code="AMEND_BU",
        action_description=f"Amended business unit {locked_bu.code} ({locked_bu.name})",
        operator=actor,
        domain=locked_bu.domain,
        previous_values=prev,
        new_values=new_vals,
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_UNIT_AMENDED,
    )
    return locked_bu


@transaction.atomic
def copy_business_unit(
    *,
    source_bu: BusinessUnit,
    destination_group: BusinessUnitGroup,
    new_code: str,
    new_name: str,
    new_description: str = "",
    copy_configuration: bool = True,
    copy_transaction_data: bool = False,
    actor,
    comment: str = "",
    request=None,
) -> BusinessUnit:
    """Controlled Business Unit copy separating configuration copy from transaction data copy."""
    _ensure_domain_admin_access(actor, source_bu.domain)
    if source_bu.domain_id != destination_group.domain_id:
        raise PermissionDenied("Cannot copy a business unit into a different organization's Domain.")

    locked_dest_group = (
        BusinessUnitGroup.objects.select_for_update()
        .select_related("domain")
        .get(pk=destination_group.pk)
    )
    domain = locked_dest_group.domain
    validated_code = validate_bu_code(new_code)
    resolved_name = (new_name or "").strip() or (new_description or "").strip()[:150]
    if not resolved_name:
        raise ValidationError({"new_name": "New business unit name or description is required."})

    _validate_bu_placement(domain=domain, group=locked_dest_group, code=validated_code)

    now = timezone.now()
    is_store_dest = locked_dest_group.group_type in (GroupType.STORE, GroupType.PACKED_STORE)
    if locked_dest_group.group_type == GroupType.PACKED_STORE:
        locked_dest_group.domain_snapshot = domain.build_snapshot()
        locked_dest_group.snapshot_captured_at = now
        locked_dest_group.save(update_fields=["domain_snapshot", "snapshot_captured_at", "updated_at"])

    copied_tx_flag = bool(copy_transaction_data and source_bu.has_posted_transactions)
    action_comment = (
        comment.strip()
        or f"Copied from {source_bu.code} ({source_bu.group.code}) -> {validated_code} ({locked_dest_group.code})"
    )

    copy_meta = {
        "source_bu_id": str(source_bu.id),
        "source_code": source_bu.code,
        "source_group_id": str(source_bu.group_id),
        "source_group_type": source_bu.group.group_type,
        "copy_configuration": bool(copy_configuration),
        "copy_transaction_data": bool(copy_transaction_data),
        "transaction_data_copied": copied_tx_flag,
        "copied_by": getattr(actor, "email", ""),
        "copied_at": now.isoformat(),
    }

    new_bu = BusinessUnit.objects.create(
        domain=domain,
        group=locked_dest_group,
        code=validated_code,
        name=resolved_name,
        description=(new_description or "").strip() or resolved_name,
        is_live_environment=(locked_dest_group.group_type == GroupType.LIVE),
        # Store / Packed Store and fresh copies always start Offline to enforce isolation/review
        connection_status=ConnectionStatus.OFFLINE,
        setup_status=(
            source_bu.setup_status
            if (copy_configuration and source_bu.setup_status != SetupStatus.READY)
            else (SetupStatus.INCOMPLETE if copy_configuration else SetupStatus.DRAFT)
        ),
        sync_required=is_store_dest,
        sync_reason=(
            f"Copied into {locked_dest_group.get_group_type_display()}; synchronize before promotion"
            if is_store_dest
            else ""
        ),
        has_posted_transactions=copied_tx_flag,
        ssc_active=(source_bu.ssc_active if copy_configuration else False),
        ssc_connectivity_status=(
            ConnectivityStatus.CONFIGURED_DISCONNECTED
            if (copy_configuration and source_bu.ssc_active)
            else ConnectivityStatus.NOT_CONFIGURED
        ),
        data_access_group=(source_bu.data_access_group if copy_configuration else None),
        language_code=(source_bu.language_code if copy_configuration else "en-GB"),
        language_description=(source_bu.language_description if copy_configuration else "English"),
        copied_from=source_bu,
        copy_metadata=copy_meta,
        last_action_code="COPY_BU",
        last_action_at=now,
        last_action_comment=action_comment,
        created_by=actor,
    )

    if copy_configuration:
        for src_acct in AccountReference.objects.filter(domain=domain, business_unit=source_bu, is_active=True):
            AccountReference.objects.get_or_create(
                domain=domain,
                business_unit=new_bu,
                account_code=src_acct.account_code,
                defaults={
                    "name": src_acct.name,
                    "account_type": src_acct.account_type,
                    "is_memo": src_acct.is_memo,
                    "is_active": src_acct.is_active,
                },
            )
        src_cfg = BusinessUnitConfig.objects.filter(business_unit=source_bu).first()
        if src_cfg is not None:
            dest_cfg, _ = BusinessUnitConfig.objects.get_or_create(business_unit=new_bu)
            for attr in (
                "pivot_currency",
                "v1_name",
                "v1_currency_code",
                "v1_post_rule",
                "v1_decimal_places",
                "v1_balancing_mode",
                "v1_rounding_threshold",
                "v1_credit_account_code",
                "v1_debit_account_code",
                "v2_name",
                "v2_post_rule",
                "v2_balancing_mode",
                "v2_credit_account_code",
                "v2_debit_account_code",
                "v3_value_type",
                "v3_name",
                "v3_currency_code",
                "v3_post_rule",
                "v3_decimal_places",
                "v3_balancing_mode",
                "v3_rounding_threshold",
                "v3_credit_account_code",
                "v3_debit_account_code",
                "v4_enabled",
                "v4_name",
                "v4_currency_mode",
                "v4_currency_code",
                "v4_post_rule",
                "v4_decimal_places",
                "v4_balancing_mode",
                "v4_rounding_threshold",
                "v4_credit_account_code",
                "v4_debit_account_code",
                "v5_enabled",
                "v5_name",
                "v5_currency_code",
                "v5_rate_source_value",
                "v5_post_rule",
                "memo_enabled",
                "memo_name",
                "memo_unit_label",
                "memo_post_rule",
                "memo_decimal_places",
                "primary_budget_ledger",
                "purchase_commitment_ledger",
                "expected_revenue_ledger",
                "financial_calendar",
                "max_periods",
                "form_background_color",
                "allow_duplicate_coa_names",
                "allow_duplicate_customer_names",
                "allow_duplicate_supplier_names",
                "decimal_separator",
                "thousand_separator",
                "order_fulfilment_decimal_places",
                "date_format",
                "month_format",
                "date_separator",
                "payment_drive_path",
            ):
                setattr(dest_cfg, attr, getattr(src_cfg, attr))
            dest_cfg.save()

        from .models import BusinessUnitAddressLink, BusinessUnitNameConfig

        src_bun = BusinessUnitNameConfig.objects.filter(business_unit=source_bu).first()
        if src_bun is not None:
            BusinessUnitNameConfig.objects.update_or_create(
                business_unit=new_bu,
                defaults={
                    "domain": domain,
                    # Do not copy lookup_code to avoid violating Domain uniqueness
                    "lookup_code": "",
                    "short_heading": src_bun.short_heading,
                    "payment_terms_group": src_bun.payment_terms_group,
                    "email": src_bun.email,
                    "invoice_address": src_bun.invoice_address,
                    "web_url": src_bun.web_url,
                    "preferred_payment_method": src_bun.preferred_payment_method,
                    "payment_receipt_method": src_bun.payment_receipt_method,
                    "updated_by": actor,
                },
            )
        for src_link in BusinessUnitAddressLink.objects.filter(business_unit=source_bu):
            BusinessUnitAddressLink.objects.get_or_create(
                business_unit=new_bu,
                designation=src_link.designation,
                defaults={
                    "address": src_link.address,
                    "notes": src_link.notes,
                    "updated_by": actor,
                },
            )

    record_bua_audit(
        entity_type=AuditEntityType.BUSINESS_UNIT,
        entity_id=str(new_bu.id),
        entity_code=new_bu.code,
        action_code="COPY_BU",
        action_description=(
            f"Copied business unit {source_bu.code} to {new_bu.code} in {locked_dest_group.get_group_type_display()} "
            f"group '{locked_dest_group.name}'"
        ),
        operator=actor,
        domain=domain,
        previous_values={"source_bu_id": str(source_bu.id), "source_code": source_bu.code},
        new_values={
            "new_bu_id": str(new_bu.id),
            "new_code": new_bu.code,
            "destination_group_id": str(locked_dest_group.id),
            "destination_group_type": locked_dest_group.group_type,
            "copy_configuration": bool(copy_configuration),
            "copy_transaction_data": bool(copy_transaction_data),
        },
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_UNIT_COPIED,
    )
    return new_bu


# ── Phase 3: General Entries Setup, Formatting & Archiving Safeguards ────────


MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def get_or_create_bu_config(bu: BusinessUnit) -> BusinessUnitConfig:
    config, _ = BusinessUnitConfig.objects.select_related("financial_calendar", "archive_to_bu").get_or_create(
        business_unit=bu
    )
    return config


def format_bu_number(
    amount: Decimal | str | int,
    config: BusinessUnitConfig,
    decimal_places: int | None = None,
) -> str:
    """Format a numeric amount deterministically using the BU's decimal/thousand separators."""
    places = config.order_fulfilment_decimal_places if decimal_places is None else int(decimal_places)
    dec = Decimal(str(amount))
    quant = Decimal(1) if places == 0 else Decimal(10) ** (-places)
    rounded = dec.quantize(quant, rounding=ROUND_HALF_UP)

    sign = "-" if rounded < 0 else ""
    abs_str = f"{abs(rounded):f}"
    if "." in abs_str:
        int_part, frac_part = abs_str.split(".", 1)
    else:
        int_part, frac_part = abs_str, ""

    # Insert thousand separator every 3 digits from right
    grouped = []
    while len(int_part) > 3:
        grouped.append(int_part[-3:])
        int_part = int_part[:-3]
    grouped.append(int_part)
    int_formatted = config.thousand_separator.join(reversed(grouped))

    if places > 0:
        return f"{sign}{int_formatted}{config.decimal_separator}{frac_part[:places].ljust(places, '0')}"
    return f"{sign}{int_formatted}"


def format_bu_date(value: date | datetime, config: BusinessUnitConfig) -> str:
    """Format a date consistently using the BU's Date Format, Month Format, and Separator."""
    d = value.date() if isinstance(value, datetime) else value
    day = f"{d.day:02d}"
    year = f"{d.year:04d}"
    month = MONTH_ABBR[d.month - 1] if config.month_format == MonthFormatChoice.ALPHABETICAL else f"{d.month:02d}"
    sep = config.date_separator

    if config.date_format == DateFormatChoice.AMERICAN:
        return f"{month}{sep}{day}{sep}{year}"
    if config.date_format == DateFormatChoice.ORIENTAL:
        return f"{year}{sep}{month}{sep}{day}"
    return f"{day}{sep}{month}{sep}{year}"


def _config_snapshot(bu: BusinessUnit, cfg: BusinessUnitConfig) -> dict:
    return {
        "name": bu.name,
        "description": bu.description,
        "pivot_currency": cfg.pivot_currency,
        "data_access_group_id": str(bu.data_access_group_id) if bu.data_access_group_id else None,
        "primary_budget_ledger": cfg.primary_budget_ledger,
        "purchase_commitment_ledger": cfg.purchase_commitment_ledger,
        "expected_revenue_ledger": cfg.expected_revenue_ledger,
        "financial_calendar_id": str(cfg.financial_calendar_id) if cfg.financial_calendar_id else None,
        "max_periods": cfg.max_periods,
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
        "payment_drive_path": cfg.payment_drive_path,
        "v1_currency_code": cfg.v1_currency_code,
        "v1_post_rule": cfg.v1_post_rule,
        "v1_balancing_mode": cfg.v1_balancing_mode,
        "v2_post_rule": cfg.v2_post_rule,
        "v2_balancing_mode": cfg.v2_balancing_mode,
        "v3_value_type": cfg.v3_value_type,
        "v3_currency_code": cfg.v3_currency_code,
        "v3_post_rule": cfg.v3_post_rule,
        "v3_balancing_mode": cfg.v3_balancing_mode,
        "v4_enabled": cfg.v4_enabled,
        "v4_currency_mode": cfg.v4_currency_mode,
        "v4_currency_code": cfg.v4_currency_code,
        "v4_post_rule": cfg.v4_post_rule,
        "v4_balancing_mode": cfg.v4_balancing_mode,
        "v5_enabled": cfg.v5_enabled,
        "v5_currency_code": cfg.v5_currency_code,
        "v5_rate_source_value": cfg.v5_rate_source_value,
        "memo_enabled": cfg.memo_enabled,
        "memo_unit_label": cfg.memo_unit_label,
        "memo_post_rule": cfg.memo_post_rule,
    }


def apply_general_entries_changes(
    *,
    bu: BusinessUnit,
    config: BusinessUnitConfig,
    general_data: dict,
    run_clean: bool = True,
) -> list[str]:
    """Apply General Entries fields onto BusinessUnitConfig (and BU.data_access_group) and validate."""
    if "data_archived" in general_data:
        raise ValidationError(
            {"data_archived": "Data Archived is system-controlled and cannot be manually amended."}
        )

    if "order_fulfilment_decimal_places" in general_data:
        new_dp = int(general_data["order_fulfilment_decimal_places"])
        if bu.has_posted_transactions and new_dp < config.order_fulfilment_decimal_places:
            raise ConflictError(
                "Reducing Order Fulfilment decimal places is not allowed after financial/order transactions have been posted."
            )
        config.order_fulfilment_decimal_places = new_dp

    if "archive_to_bu_id" in general_data:
        new_archive_id = general_data["archive_to_bu_id"]
        old_archive_id = str(config.archive_to_bu_id) if config.archive_to_bu_id else None
        normalized_new = str(new_archive_id) if new_archive_id else None
        if normalized_new != old_archive_id:
            if config.data_archived:
                raise ConflictError(
                    "Archive From/To relationship cannot be changed after archiving has been performed."
                )
            source_link = getattr(bu, "archive_source_config", None)
            if source_link and source_link.data_archived:
                raise ConflictError(
                    "Archive From/To relationship cannot be changed after archiving has been performed."
                )
            if normalized_new:
                target_bu = BusinessUnit.objects.filter(id=normalized_new, domain=bu.domain).first()
                if target_bu is None:
                    raise ValidationError({"archive_to_bu_id": "Archive business unit must belong to the same Domain."})
                config.archive_to_bu = target_bu
                if target_bu.archive_designation != ArchiveDesignation.ARCHIVE:
                    target_bu.archive_designation = ArchiveDesignation.ARCHIVE
                    target_bu.save(update_fields=["archive_designation", "updated_at"])
            else:
                prev_target = config.archive_to_bu
                config.archive_to_bu = None
                if prev_target and prev_target.archive_designation == ArchiveDesignation.ARCHIVE:
                    prev_target.archive_designation = ArchiveDesignation.LIVE
                    prev_target.save(update_fields=["archive_designation", "updated_at"])

    if "data_access_group_id" in general_data:
        dag_id = general_data["data_access_group_id"]
        if dag_id:
            dag = DataAccessGroup.objects.filter(id=dag_id, domain=bu.domain).first()
            if dag is None:
                raise ValidationError({"data_access_group_id": "Data Access Group must belong to the same Domain."})
            bu.data_access_group = dag
        else:
            bu.data_access_group = None

    if "financial_calendar_id" in general_data:
        cal_id = general_data["financial_calendar_id"]
        if cal_id:
            cal = FinancialCalendar.objects.filter(id=cal_id, domain=bu.domain).first()
            if cal is None:
                raise ValidationError({"financial_calendar_id": "Financial calendar must belong to the same Domain."})
            config.financial_calendar = cal
        else:
            config.financial_calendar = None

    direct_fields = (
        "pivot_currency",
        "primary_budget_ledger",
        "purchase_commitment_ledger",
        "expected_revenue_ledger",
        "max_periods",
        "form_background_color",
        "allow_duplicate_coa_names",
        "allow_duplicate_customer_names",
        "allow_duplicate_supplier_names",
        "decimal_separator",
        "thousand_separator",
        "date_format",
        "month_format",
        "date_separator",
        "payment_drive_path",
    )
    for field in direct_fields:
        if field in general_data:
            setattr(config, field, general_data[field])

    if run_clean:
        config.full_clean()
    return evaluate_payment_drive(config.payment_drive_path)


def apply_currency_values_1_to_3(
    *,
    bu: BusinessUnit,
    config: BusinessUnitConfig,
    value1_data: dict | None = None,
    value2_data: dict | None = None,
    value3_data: dict | None = None,
    value4_data: dict | None = None,
    value5_data: dict | None = None,
    memo_data: dict | None = None,
) -> None:
    """Apply Value 1–5 and Memo configuration changes with posted-transaction safeguards."""
    v1 = dict(value1_data or {})
    v2 = dict(value2_data or {})
    v3 = dict(value3_data or {})
    v4 = dict(value4_data or {})
    v5 = dict(value5_data or {})
    memo = dict(memo_data or {})

    if bu.has_posted_transactions:
        if "v1_currency_code" in v1 and (v1["v1_currency_code"] or "").strip().upper() != config.v1_currency_code:
            raise ConflictError("Base Currency (Value 1) cannot be changed after transactions have been posted.")
        if "v1_decimal_places" in v1 and int(v1["v1_decimal_places"]) < config.v1_decimal_places:
            raise ConflictError("Base Currency decimal places cannot be reduced after transactions have been posted.")
        if "v3_value_type" in v3 and config.v3_value_type != "NOT_DEFINED" and v3["v3_value_type"] != config.v3_value_type:
            raise ConflictError("Value 3 currency type cannot be changed after transactions have been posted.")
        if "v3_currency_code" in v3 and config.v3_currency_code and (v3["v3_currency_code"] or "").strip().upper() != config.v3_currency_code:
            raise ConflictError("Value 3 currency code cannot be changed after transactions have been posted.")
        if "v3_decimal_places" in v3 and int(v3["v3_decimal_places"]) < config.v3_decimal_places:
            raise ConflictError("Value 3 decimal places cannot be reduced after transactions have been posted.")
        if "v4_enabled" in v4 and config.v4_enabled and not bool(v4["v4_enabled"]):
            raise ConflictError("Enabled Value 4 currency cannot be disabled after transactions have been posted.")
        if "v4_currency_mode" in v4 and config.v4_enabled and v4["v4_currency_mode"] != config.v4_currency_mode:
            raise ConflictError("Value 4 currency mode cannot be changed after transactions have been posted.")
        if "v4_currency_code" in v4 and config.v4_currency_code and (v4["v4_currency_code"] or "").strip().upper() != config.v4_currency_code:
            raise ConflictError("Value 4 currency code cannot be changed after transactions have been posted.")
        if "v4_decimal_places" in v4 and int(v4["v4_decimal_places"]) < config.v4_decimal_places:
            raise ConflictError("Value 4 decimal places cannot be reduced after transactions have been posted.")
        if "v5_enabled" in v5 and config.v5_enabled and not bool(v5["v5_enabled"]):
            raise ConflictError("Enabled Value 5 currency cannot be disabled after transactions have been posted.")
        if "v5_currency_code" in v5 and config.v5_currency_code and (v5["v5_currency_code"] or "").strip().upper() != config.v5_currency_code:
            raise ConflictError("Value 5 currency code cannot be changed after transactions have been posted.")
        if "memo_enabled" in memo and config.memo_enabled and not bool(memo["memo_enabled"]):
            raise ConflictError("Enabled Memo Value cannot be disabled after transactions have been posted.")
        if "memo_decimal_places" in memo and int(memo["memo_decimal_places"]) < config.memo_decimal_places:
            raise ConflictError("Memo decimal places cannot be reduced after transactions have been posted.")

    for payload, fields in (
        (
            v1,
            (
                "v1_name",
                "v1_currency_code",
                "v1_post_rule",
                "v1_decimal_places",
                "v1_balancing_mode",
                "v1_rounding_threshold",
                "v1_credit_account_code",
                "v1_debit_account_code",
            ),
        ),
        (
            v2,
            (
                "v2_name",
                "v2_post_rule",
                "v2_balancing_mode",
                "v2_credit_account_code",
                "v2_debit_account_code",
            ),
        ),
        (
            v3,
            (
                "v3_value_type",
                "v3_name",
                "v3_currency_code",
                "v3_post_rule",
                "v3_decimal_places",
                "v3_balancing_mode",
                "v3_rounding_threshold",
                "v3_credit_account_code",
                "v3_debit_account_code",
            ),
        ),
        (
            v4,
            (
                "v4_enabled",
                "v4_name",
                "v4_currency_mode",
                "v4_currency_code",
                "v4_post_rule",
                "v4_decimal_places",
                "v4_balancing_mode",
                "v4_rounding_threshold",
                "v4_credit_account_code",
                "v4_debit_account_code",
            ),
        ),
        (
            v5,
            (
                "v5_enabled",
                "v5_name",
                "v5_currency_code",
                "v5_rate_source_value",
                "v5_post_rule",
            ),
        ),
        (
            memo,
            (
                "memo_enabled",
                "memo_name",
                "memo_unit_label",
                "memo_post_rule",
                "memo_decimal_places",
            ),
        ),
    ):
        for fld in fields:
            if fld in payload:
                setattr(config, fld, payload[fld])


@transaction.atomic
def update_business_unit_setup(
    *,
    bu: BusinessUnit,
    actor,
    header_data: dict | None = None,
    general_data: dict | None = None,
    value1_data: dict | None = None,
    value2_data: dict | None = None,
    value3_data: dict | None = None,
    value4_data: dict | None = None,
    value5_data: dict | None = None,
    memo_data: dict | None = None,
    comment: str = "",
    request=None,
) -> tuple[BusinessUnit, BusinessUnitConfig, list[str]]:
    """Persist validated Business Unit Setup (Header, General Entries, Values 1–5 & Memo) with audit diff."""
    _ensure_domain_admin_access(actor, bu.domain)
    locked_bu = BusinessUnit.objects.select_for_update().select_related("domain", "group").get(pk=bu.pk)
    config = get_or_create_bu_config(locked_bu)
    prev_snapshot = _config_snapshot(locked_bu, config)

    header_data = dict(header_data or {})
    general_data = dict(general_data or {})

    if "code" in header_data and normalize_bu_code(header_data["code"]) != locked_bu.code:
        raise ValidationError({"code": "Business unit code is immutable after creation."})

    if "setup_status" in header_data:
        requested_status = header_data["setup_status"]
        if requested_status == SetupStatus.READY and locked_bu.setup_status != SetupStatus.READY:
            raise ValidationError(
                {"setup_status": "Business unit cannot be marked Ready until all Phase 7 setup dependencies are met."}
            )
        if requested_status in (SetupStatus.DRAFT, SetupStatus.INCOMPLETE):
            locked_bu.setup_status = requested_status

    if "name" in header_data:
        new_name = (header_data["name"] or "").strip()
        if not new_name:
            raise ValidationError({"name": "Business unit name cannot be blank."})
        locked_bu.name = new_name
    if "description" in header_data:
        locked_bu.description = (header_data["description"] or "").strip()
    if "language_code" in header_data:
        locked_bu.language_code = (header_data["language_code"] or "en-GB").strip()
    if "language_description" in header_data:
        locked_bu.language_description = (header_data["language_description"] or "English").strip()
    if "ssc_active" in header_data:
        locked_bu.ssc_active = bool(header_data["ssc_active"])

    if "group_id" in header_data and str(header_data["group_id"]) != str(locked_bu.group_id):
        dest_group = (
            BusinessUnitGroup.objects.select_for_update()
            .filter(id=header_data["group_id"], domain=locked_bu.domain)
            .first()
        )
        if dest_group is None:
            raise ValidationError({"group_id": "Destination group must belong to the same Domain."})
        if locked_bu.has_posted_transactions and dest_group.group_type != locked_bu.group.group_type:
            raise ConflictError(
                "Cannot move a business unit with posted transactions to a different group type."
            )
        _validate_bu_placement(
            domain=locked_bu.domain,
            group=dest_group,
            code=locked_bu.code,
            exclude_bu_id=locked_bu.id,
        )
        locked_bu.group = dest_group
        locked_bu.is_live_environment = dest_group.group_type == GroupType.LIVE
        if not locked_bu.is_live_environment:
            locked_bu.connection_status = ConnectionStatus.OFFLINE

    warnings = apply_general_entries_changes(
        bu=locked_bu, config=config, general_data=general_data, run_clean=False
    )
    apply_currency_values_1_to_3(
        bu=locked_bu,
        config=config,
        value1_data=value1_data,
        value2_data=value2_data,
        value3_data=value3_data,
        value4_data=value4_data,
        value5_data=value5_data,
        memo_data=memo_data,
    )
    config.full_clean()

    if locked_bu.setup_status == SetupStatus.DRAFT and (
        general_data or value1_data or value2_data or value3_data or value4_data or value5_data or memo_data
    ):
        locked_bu.setup_status = SetupStatus.INCOMPLETE

    now = timezone.now()
    action_comment = comment.strip() or f"Updated Business Unit Setup for {locked_bu.code}"
    locked_bu.last_action_code = "SETUP_GENERAL"
    locked_bu.last_action_at = now
    locked_bu.last_action_comment = action_comment
    locked_bu.save()

    config.config_version += 1
    config.save()

    new_snapshot = _config_snapshot(locked_bu, config)
    record_bua_audit(
        entity_type=AuditEntityType.BUSINESS_UNIT,
        entity_id=str(locked_bu.id),
        entity_code=locked_bu.code,
        action_code="SETUP_GENERAL",
        action_description=f"Updated Header & General Entries setup for {locked_bu.code}",
        operator=actor,
        domain=locked_bu.domain,
        previous_values=prev_snapshot,
        new_values=new_snapshot,
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_SETUP_UPDATED,
    )
    return locked_bu, config, warnings
