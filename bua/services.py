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

from datetime import timedelta
from typing import Iterable

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from audit.models import AuditEvent, AuditLog
from licensing.models import ClientOrganization

from .models import (
    AuditEntityType,
    AuditResult,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitGroup,
    ConnectionStatus,
    Domain,
    OperatorSession,
    SessionScope,
)
from .permissions import is_platform_admin, scope_business_units_for_user, scope_domains_for_user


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
        operator_email=getattr(operator, "email", "") or "",
        previous_values=previous_values or {},
        new_values=new_values or {},
        comment=comment or "",
        result=result,
        is_cross_organization=is_cross_org,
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
        if group.connection_status != ConnectionStatus.ONLINE:
            raise ConnectionBlockedError(
                f"Business unit group '{group.name}' is {group.get_connection_status_display()} and rejects new connections."
            )
        if business_unit.connection_status != ConnectionStatus.ONLINE:
            raise ConnectionBlockedError(
                f"Business unit '{business_unit.code}' is {business_unit.get_connection_status_display()} and rejects new connections."
            )

        existing = OperatorSession.objects.filter(
            user=user,
            business_unit=business_unit,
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
