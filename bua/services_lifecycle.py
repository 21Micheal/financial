"""
bua/services_lifecycle.py

Phase 6 Extension (Stage 2):
  - Business Unit Movement Between Groups (validate + atomic move)
  - Controlled Take Offline & Put Online (single BU + group batch with SSC adapter)
  - IntegrationDisconnectAdapter (SSC runtime suspension without ION/EDM)
  - Operator Default Business Unit & All-Groups-Offline fallback context
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from audit.models import AuditEvent

from .models import (
    AuditEntityType,
    AuditResult,
    BUAAuditLog,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitConfig,
    BusinessUnitGroup,
    BusinessUnitOperationLock,
    ConnectionStatus,
    ConnectivityStatus,
    Domain,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
    OperationJobStatus,
    OperationJobType,
    OperationLockType,
    OperatorPreference,
    OperatorSession,
    SetupStatus,
)
from .permissions import is_bua_admin, is_platform_admin, scope_business_units_for_user
from .services import (
    ActiveOperatorsBlockingOfflineError,
    ConflictError,
    _ensure_domain_admin_access,
    get_or_create_bu_config,
    get_session_idle_timeout_seconds,
    record_bua_audit,
    sweep_stale_sessions,
)
from .services_access import evaluate_user_bu_access, sweep_expired_operation_locks
from .services_currency import validate_currency_readiness


# ── Integration Disconnect Adapter (SSC Only) ────────────────────────────────


class IntegrationDisconnectAdapter(ABC):
    """Extensible adapter interface invoked during controlled Offline transitions."""

    integration_key: str = ""
    integration_label: str = ""

    @abstractmethod
    def inspect(self, entity) -> dict:
        """Return honest configuration vs runtime connectivity status."""

    @abstractmethod
    def suspend(self, entity, *, actor, comment: str = "", request=None) -> dict:
        """Suspend active runtime connectivity cleanly without dropping configuration."""


class SSCDisconnectAdapter(IntegrationDisconnectAdapter):
    integration_key = "SSC"
    integration_label = "SunSystems Connect (SSC)"

    def inspect(self, entity) -> dict:
        active = bool(getattr(entity, "ssc_active", False))
        status = getattr(entity, "ssc_connectivity_status", ConnectivityStatus.NOT_CONFIGURED)
        return {
            "integration": self.integration_key,
            "label": self.integration_label,
            "configured": active,
            "connectivity_status": status,
            "will_suspend": active and status == ConnectivityStatus.CONNECTED,
        }

    def suspend(self, entity, *, actor, comment: str = "", request=None) -> dict:
        active = bool(getattr(entity, "ssc_active", False))
        prev_conn = getattr(entity, "ssc_connectivity_status", ConnectivityStatus.NOT_CONFIGURED)
        if not active:
            return {
                "integration": self.integration_key,
                "suspended": False,
                "status": ConnectivityStatus.NOT_CONFIGURED,
                "note": "SSC is not configured.",
            }
        if prev_conn == ConnectivityStatus.CONNECTED:
            now = timezone.now()
            entity.ssc_connectivity_status = ConnectivityStatus.CONFIGURED_DISCONNECTED
            entity.ssc_last_checked_at = now
            entity.save(update_fields=["ssc_connectivity_status", "ssc_last_checked_at", "updated_at"])

            if isinstance(entity, BusinessUnit):
                domain = entity.domain
                ent_type = AuditEntityType.SSC
            else:
                domain = entity.domain
                ent_type = AuditEntityType.GROUP

            record_bua_audit(
                entity_type=ent_type,
                entity_id=str(entity.id),
                entity_code=entity.code,
                action_code="SSC_SUSPENDED_OFFLINE",
                action_description=f"Suspended active SSC runtime connection on {entity.code} during Offline transition",
                operator=actor,
                domain=domain,
                previous_values={"ssc_connectivity_status": prev_conn},
                new_values={"ssc_connectivity_status": entity.ssc_connectivity_status},
                comment=comment or "SSC suspended for Offline transition",
                request=request,
                central_event=AuditEvent.BUA_STATUS_CHANGED,
            )
            return {
                "integration": self.integration_key,
                "suspended": True,
                "status": entity.ssc_connectivity_status,
                "note": "Active SSC runtime session suspended cleanly; configuration flag preserved.",
            }

        return {
            "integration": self.integration_key,
            "suspended": False,
            "status": prev_conn,
            "note": f"SSC configured ({prev_conn}); no live session required suspension.",
        }


INTEGRATION_DISCONNECT_ADAPTERS: list[IntegrationDisconnectAdapter] = [SSCDisconnectAdapter()]


# ── Helpers ───────────────────────────────────────────────────────────────────


def _env_label(group: BusinessUnitGroup) -> str:
    return f"{group.get_group_type_display()} / {group.code}"


def _active_locks_for_bu(bu: BusinessUnit) -> list[BusinessUnitOperationLock]:
    sweep_expired_operation_locks(domain=bu.domain)
    return list(
        BusinessUnitOperationLock.objects.filter(
            domain=bu.domain,
            is_active=True,
        )
        .filter(Q(business_unit=bu) | Q(group=bu.group))
        .select_related("locked_by")
    )


def _active_jobs_for_bu(bu: BusinessUnit, *, exclude_job_types=()) -> list[BUAOperationJob]:
    active_statuses = (
        OperationJobStatus.QUEUED,
        OperationJobStatus.PREPARING,
        OperationJobStatus.VALIDATING,
        OperationJobStatus.READY,
        OperationJobStatus.RUNNING,
        OperationJobStatus.FINALIZING,
    )
    qs = BUAOperationJob.objects.filter(domain=bu.domain, status__in=active_statuses).filter(
        Q(business_unit=bu) | Q(group=bu.group)
    )
    if exclude_job_types:
        qs = qs.exclude(operation_type__in=exclude_job_types)
    return list(qs)


def _active_sessions_detail(domain: Domain, *, group: BusinessUnitGroup | None = None, bu: BusinessUnit | None = None) -> list[dict]:
    sweep_stale_sessions(domain=domain)
    cutoff = timezone.now() - timedelta(seconds=get_session_idle_timeout_seconds())
    qs = OperatorSession.objects.filter(
        domain=domain,
        is_active=True,
        last_heartbeat_at__gte=cutoff,
    ).select_related("user", "business_unit", "group")
    if bu is not None:
        qs = qs.filter(business_unit=bu)
    elif group is not None:
        qs = qs.filter(group=group)

    now = timezone.now()
    return [
        {
            "id": str(s.id),
            "user_id": str(s.user_id),
            "user_email": s.user.email,
            "session_scope": s.session_scope,
            "business_unit_code": s.business_unit.code if s.business_unit_id else None,
            "last_heartbeat_at": s.last_heartbeat_at.isoformat(),
            "idle_seconds": max(0, int((now - s.last_heartbeat_at).total_seconds())),
        }
        for s in qs.order_by("user__email", "-last_heartbeat_at")
    ]


# ── Section 6: Move Business Unit Between Groups ──────────────────────────────


def validate_move_business_unit(
    *,
    bu: BusinessUnit,
    destination_group: BusinessUnitGroup | None,
    actor,
) -> dict:
    """Evaluate all preconditions & destination rules for moving a Business Unit."""
    _ensure_domain_admin_access(actor, bu.domain)
    sweep_stale_sessions(domain=bu.domain)
    sweep_expired_operation_locks(domain=bu.domain)

    blocking_reasons: list[str] = []
    warnings: list[str] = []

    if bu.connection_status != ConnectionStatus.OFFLINE:
        blocking_reasons.append(
            f"Business unit '{bu.code}' must be Offline before moving (current status: {bu.get_connection_status_display()})."
        )

    sessions = _active_sessions_detail(bu.domain, bu=bu)
    if sessions:
        blocking_reasons.append(
            f"Business unit '{bu.code}' has {len(sessions)} active operator session(s). Disconnect all sessions first."
        )

    if bu.sync_required or bu.domain.sync_required:
        blocking_reasons.append(
            f"Business unit '{bu.code}' requires Domain synchronization before it can be moved."
        )

    locks = _active_locks_for_bu(bu)
    if locks:
        blocking_reasons.append(
            f"Business unit '{bu.code}' is locked by an active {locks[0].operation_type} operation."
        )

    active_jobs = _active_jobs_for_bu(bu)
    if active_jobs:
        blocking_reasons.append(
            f"Business unit '{bu.code}' has an in-progress {active_jobs[0].operation_type} job ({active_jobs[0].status})."
        )

    # Check if an archive relationship would be violated
    cfg = getattr(bu, "config", None)
    dest_summary = None
    if destination_group is None:
        blocking_reasons.append("Select an eligible destination Business Unit Group.")
    else:
        if destination_group.domain_id != bu.domain_id:
            raise PermissionDenied("Cannot move a Business Unit across ClientOrganization / Domain boundaries.")

        dest_summary = {
            "id": str(destination_group.id),
            "code": destination_group.code,
            "name": destination_group.name,
            "group_type": destination_group.group_type,
            "group_type_display": destination_group.get_group_type_display(),
            "current_unit_count": destination_group.business_units.count(),
            "max_business_units": MAX_BUSINESS_UNITS_PER_GROUP,
        }

        if destination_group.id == bu.group_id:
            blocking_reasons.append(f"Business unit '{bu.code}' already belongs to group '{destination_group.name}'.")

        dest_locks = list(BusinessUnitOperationLock.objects.filter(group=destination_group, is_active=True))
        if dest_locks:
            blocking_reasons.append(
                f"Destination group '{destination_group.name}' is locked by an active {dest_locks[0].operation_type} operation."
            )

        dest_count = BusinessUnit.objects.filter(group=destination_group).exclude(pk=bu.pk).count()
        if dest_count >= MAX_BUSINESS_UNITS_PER_GROUP:
            blocking_reasons.append(
                f"Destination group '{destination_group.name}' has reached the maximum limit of {MAX_BUSINESS_UNITS_PER_GROUP} business units."
            )

        if BusinessUnit.objects.filter(group=destination_group, code=bu.code).exclude(pk=bu.pk).exists():
            blocking_reasons.append(
                f"Destination group '{destination_group.name}' already contains a business unit with code '{bu.code}'."
            )

        if destination_group.group_type == GroupType.LIVE:
            if (
                BusinessUnit.objects.filter(domain=bu.domain, is_live_environment=True, code=bu.code)
                .exclude(pk=bu.pk)
                .exists()
            ):
                blocking_reasons.append(
                    f"Another Live business unit with code '{bu.code}' already exists in Domain '{bu.domain.name}'."
                )

        if destination_group.group_type != bu.group.group_type and (
            (cfg and cfg.archive_to_bu_id and destination_group.group_type != GroupType.LIVE)
            or hasattr(bu, "archive_source_config")
        ):
            warnings.append(
                "Business unit participates in a 1-to-1 Archive pairing. Verify archive destination semantics before moving across group types."
            )

        if destination_group.group_type in (GroupType.STORE, GroupType.PACKED_STORE):
            warnings.append(
                f"Destination '{destination_group.name}' is a {destination_group.get_group_type_display()} group: "
                "the business unit will be restricted from normal operational ERP modules and remain Offline."
            )
        else:
            warnings.append(
                "Moving to another Live group preserves financial history; the business unit will remain Offline after the move until explicitly brought Online."
            )

    return {
        "eligible": len(blocking_reasons) == 0,
        "blocking_reasons": blocking_reasons,
        "warnings": warnings,
        "source_group": {
            "id": str(bu.group_id),
            "code": bu.group.code,
            "name": bu.group.name,
            "group_type": bu.group.group_type,
            "group_type_display": bu.group.get_group_type_display(),
        },
        "destination_group": dest_summary,
    }


@transaction.atomic
def move_business_unit(
    *,
    bu: BusinessUnit,
    destination_group: BusinessUnitGroup,
    actor,
    comment: str = "",
    request=None,
) -> tuple[BusinessUnit, BUAOperationJob]:
    """Atomically move a synchronized Offline Business Unit to another eligible group in the same Domain."""
    _ensure_domain_admin_access(actor, bu.domain)
    if destination_group.domain_id != bu.domain_id:
        raise PermissionDenied("Cannot move a Business Unit across ClientOrganization / Domain boundaries.")

    # Deterministic group lock order to avoid deadlocks
    group_ids = sorted([bu.group_id, destination_group.id], key=str)
    locked_groups = {
        g.id: g
        for g in BusinessUnitGroup.objects.select_for_update()
        .select_related("domain")
        .filter(id__in=group_ids)
    }
    locked_bu = (
        BusinessUnit.objects.select_for_update()
        .select_related("domain", "group")
        .get(pk=bu.pk)
    )
    src_group = locked_groups[locked_bu.group_id]
    dest_group = locked_groups[destination_group.id]

    validation = validate_move_business_unit(bu=locked_bu, destination_group=dest_group, actor=actor)
    if not validation["eligible"]:
        raise ConflictError(" ".join(validation["blocking_reasons"]))

    now = timezone.now()
    action_comment = (comment or "").strip() or f"Moved {locked_bu.code} from {src_group.code} to {dest_group.code}"

    if dest_group.group_type == GroupType.PACKED_STORE and not dest_group.domain_snapshot:
        dest_group.domain_snapshot = locked_bu.domain.build_snapshot()
        dest_group.snapshot_captured_at = now
        dest_group.save(update_fields=["domain_snapshot", "snapshot_captured_at", "updated_at"])

    src_env = _env_label(src_group)
    dest_env = _env_label(dest_group)

    locked_bu.group = dest_group
    locked_bu.is_live_environment = dest_group.group_type == GroupType.LIVE
    # Enforce Offline after move regardless of destination group status
    locked_bu.connection_status = ConnectionStatus.OFFLINE
    locked_bu.last_action_code = "MOVED"
    locked_bu.last_action_at = now
    locked_bu.last_action_comment = action_comment
    locked_bu.save()

    job = BUAOperationJob.objects.create(
        operation_type=OperationJobType.MOVE_BU,
        organization=locked_bu.domain.organization,
        domain=locked_bu.domain,
        group=dest_group,
        business_unit=locked_bu,
        entity_type_snapshot=AuditEntityType.BUSINESS_UNIT,
        entity_code_snapshot=locked_bu.code,
        entity_name_snapshot=locked_bu.name,
        status=OperationJobStatus.COMPLETED,
        stage="Completed",
        progress_percent=100,
        records_total=1,
        records_processed=1,
        records_succeeded=1,
        warnings_json=validation["warnings"],
        result_summary_json={
            "source_group_id": str(src_group.id),
            "source_group_code": src_group.code,
            "destination_group_id": str(dest_group.id),
            "destination_group_code": dest_group.code,
            "post_move_status": ConnectionStatus.OFFLINE,
        },
        comment=action_comment,
        requested_by=actor,
        started_at=now,
        completed_at=now,
    )

    record_bua_audit(
        entity_type=AuditEntityType.BUSINESS_UNIT,
        entity_id=str(locked_bu.id),
        entity_code=locked_bu.code,
        action_code="MOVED",
        action_description=f"Moved Business Unit {locked_bu.code} from {src_group.name} to {dest_group.name}",
        operator=actor,
        domain=locked_bu.domain,
        previous_values={
            "group_id": str(src_group.id),
            "group_code": src_group.code,
            "group_name": src_group.name,
            "group_type": src_group.group_type,
        },
        new_values={
            "group_id": str(dest_group.id),
            "group_code": dest_group.code,
            "group_name": dest_group.name,
            "group_type": dest_group.group_type,
            "connection_status": ConnectionStatus.OFFLINE,
        },
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_UNIT_MOVED,
        group_code_snapshot=src_group.code,
        target_group_code=dest_group.code,
        target_bu_code=locked_bu.code,
        source_environment=src_env,
        target_environment=dest_env,
        post_action_status=ConnectionStatus.OFFLINE,
        operation_job_id=job.id,
    )
    return locked_bu, job


# ── Section 7 & 8: Controlled Take Offline & Put Online ──────────────────────


def preflight_take_offline(*, entity, entity_type: str, actor) -> dict:
    """Inspect active operators, locks, running jobs, and SSC state before Take Offline."""
    if entity_type == AuditEntityType.DOMAIN:
        raise ValidationError({"entity_type": "Domain is the central environment and cannot be taken Offline."})

    if entity_type == AuditEntityType.GROUP:
        domain = entity.domain
        _ensure_domain_admin_access(actor, domain)
        sessions = _active_sessions_detail(domain, group=entity)
        sweep_expired_operation_locks(domain=domain)
        units = list(entity.business_units.order_by("code"))
        locks = list(
            BusinessUnitOperationLock.objects.filter(
                domain=domain,
                is_active=True,
            )
            .filter(Q(group=entity) | Q(business_unit__in=units))
            .select_related("business_unit", "locked_by")
        )
        integrations = [adapter.inspect(entity) for adapter in INTEGRATION_DISCONNECT_ADAPTERS]

        breakdown = []
        for u in units:
            u_sessions = [s for s in sessions if s["business_unit_code"] == u.code]
            u_locks = [lk for lk in locks if lk.business_unit_id == u.id or lk.group_id == entity.id]
            if u.connection_status == ConnectionStatus.OFFLINE:
                state_tag = "already_offline"
            elif u_locks:
                state_tag = "blocked_by_lock"
            elif u_sessions:
                state_tag = "requires_force_or_drain"
            elif u.connection_status == ConnectionStatus.GOING_OFFLINE:
                state_tag = "going_offline"
            else:
                state_tag = "ready_to_disconnect"
            breakdown.append(
                {
                    "id": str(u.id),
                    "code": u.code,
                    "name": u.name,
                    "status": u.connection_status,
                    "status_display": u.get_connection_status_display(),
                    "active_operators": len({s["user_id"] for s in u_sessions}),
                    "active_locks": [lk.operation_type for lk in u_locks],
                    "ssc_status": u.ssc_connectivity_status,
                    "eligibility": state_tag,
                }
            )
        has_online_or_draining = any(u.connection_status != ConnectionStatus.OFFLINE for u in units)
        already_all_offline = (
            entity.connection_status == ConnectionStatus.OFFLINE and not has_online_or_draining
        )
        group_blocked_by_lock = any(
            lk.operation_type != OperationLockType.STATUS_DRAIN
            for lk in locks
            if lk.group_id == entity.id
        )
        group_blocking_reasons = []
        if already_all_offline:
            group_blocking_reasons.append(f"Group '{entity.name}' and all its business units are already Offline.")
        if group_blocked_by_lock:
            group_blocking_reasons.append(f"Group '{entity.name}' is locked by an active administrative operation.")
        return {
            "entity_type": entity_type,
            "entity_id": str(entity.id),
            "entity_code": entity.code,
            "entity_name": entity.name,
            "current_status": entity.connection_status,
            "can_take_offline": not already_all_offline and not group_blocked_by_lock,
            "blocking_reasons": group_blocking_reasons,
            "active_operators_count": len({s["user_id"] for s in sessions}),
            "active_sessions": sessions,
            "active_locks": [
                {
                    "id": str(lk.id),
                    "operation_type": lk.operation_type,
                    "business_unit_code": lk.business_unit.code if lk.business_unit_id else None,
                    "notes": lk.notes,
                }
                for lk in locks
            ],
            "integrations": integrations,
            "group_units_breakdown": breakdown,
        }

    if entity_type == AuditEntityType.BUSINESS_UNIT:
        domain = entity.domain
        _ensure_domain_admin_access(actor, domain)
        sessions = _active_sessions_detail(domain, bu=entity)
        locks = _active_locks_for_bu(entity)
        non_drain_locks = [lk for lk in locks if lk.operation_type != OperationLockType.STATUS_DRAIN]
        integrations = [adapter.inspect(entity) for adapter in INTEGRATION_DISCONNECT_ADAPTERS]
        bu_blocking_reasons = []
        if entity.connection_status == ConnectionStatus.OFFLINE:
            bu_blocking_reasons.append(f"Business unit '{entity.code}' is already Offline.")
        if non_drain_locks:
            bu_blocking_reasons.append(f"Blocked by active {non_drain_locks[0].operation_type} lock.")
        return {
            "entity_type": entity_type,
            "entity_id": str(entity.id),
            "entity_code": entity.code,
            "entity_name": entity.name,
            "current_status": entity.connection_status,
            "can_take_offline": len(bu_blocking_reasons) == 0,
            "blocking_reasons": bu_blocking_reasons,
            "active_operators_count": len({s["user_id"] for s in sessions}),
            "active_sessions": sessions,
            "active_locks": [
                {"id": str(lk.id), "operation_type": lk.operation_type, "notes": lk.notes}
                for lk in locks
            ],
            "integrations": integrations,
        }

    raise ValidationError({"entity_type": "Unsupported entity type."})


def _disconnect_single_bu(
    *,
    bu: BusinessUnit,
    actor,
    mode: str,
    force_disconnect: bool,
    suspend_integrations: bool,
    comment: str,
    request,
    job_id,
) -> dict:
    locked_bu = BusinessUnit.objects.select_for_update().select_related("domain", "group").get(pk=bu.pk)
    prev_status = locked_bu.connection_status
    now = timezone.now()

    locks = [lk for lk in _active_locks_for_bu(locked_bu) if lk.operation_type != OperationLockType.STATUS_DRAIN]
    if locks:
        reason = f"Blocked by active {locks[0].operation_type} operation lock."
        return {
            "id": str(locked_bu.id),
            "code": locked_bu.code,
            "name": locked_bu.name,
            "outcome": "FAILED",
            "status": locked_bu.connection_status,
            "reason": reason,
            "integration_results": [],
        }

    if locked_bu.connection_status == ConnectionStatus.OFFLINE:
        return {
            "id": str(locked_bu.id),
            "code": locked_bu.code,
            "name": locked_bu.name,
            "outcome": "ALREADY_OFFLINE",
            "status": ConnectionStatus.OFFLINE,
            "reason": "Already Offline.",
            "integration_results": [],
        }

    cutoff = now - timedelta(seconds=get_session_idle_timeout_seconds())
    active_qs = OperatorSession.objects.filter(
        business_unit=locked_bu,
        is_active=True,
        last_heartbeat_at__gte=cutoff,
    )
    active_ops = active_qs.values("user_id").distinct().count()

    if active_ops > 0 and not force_disconnect and mode != "drain":
        return {
            "id": str(locked_bu.id),
            "code": locked_bu.code,
            "name": locked_bu.name,
            "outcome": "BLOCKED_OPERATORS",
            "status": locked_bu.connection_status,
            "reason": f"{active_ops} active operator(s) connected. Choose controlled drain (Going Offline) or force disconnect.",
            "integration_results": [],
        }

    integration_results = []
    if active_ops > 0 and mode == "drain" and not force_disconnect:
        locked_bu.connection_status = ConnectionStatus.GOING_OFFLINE
        action_code = "GOING_OFFLINE"
        outcome = "GOING_OFFLINE"
        reason = f"Going Offline: draining {active_ops} active operator session(s); new connections blocked."
    else:
        if active_ops > 0 and force_disconnect:
            active_qs.update(is_active=False, ended_at=now, end_reason="FORCE_OFFLINE")
            action_code = "FORCE_OFFLINE"
        else:
            action_code = "TAKEN_OFFLINE"
        if suspend_integrations:
            for adapter in INTEGRATION_DISCONNECT_ADAPTERS:
                integration_results.append(adapter.suspend(locked_bu, actor=actor, comment=comment, request=request))
        locked_bu.connection_status = ConnectionStatus.OFFLINE
        outcome = "OFFLINE"
        reason = "Disconnected cleanly and set Offline."

    action_comment = (comment or "").strip() or reason
    locked_bu.last_action_code = action_code
    locked_bu.last_action_at = now
    locked_bu.last_action_comment = action_comment[:255]
    locked_bu.save(
        update_fields=[
            "connection_status",
            "last_action_code",
            "last_action_at",
            "last_action_comment",
            "updated_at",
        ]
    )

    record_bua_audit(
        entity_type=AuditEntityType.BUSINESS_UNIT,
        entity_id=str(locked_bu.id),
        entity_code=locked_bu.code,
        action_code=action_code,
        action_description=f"{locked_bu.code}: {prev_status} -> {locked_bu.connection_status}",
        operator=actor,
        domain=locked_bu.domain,
        previous_values={"connection_status": prev_status, "active_operators": active_ops},
        new_values={
            "connection_status": locked_bu.connection_status,
            "force_disconnect": force_disconnect,
            "integration_results": integration_results,
        },
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_STATUS_CHANGED,
        group_code_snapshot=locked_bu.group.code,
        source_environment=_env_label(locked_bu.group),
        post_action_status=locked_bu.connection_status,
        operation_job_id=job_id,
    )

    return {
        "id": str(locked_bu.id),
        "code": locked_bu.code,
        "name": locked_bu.name,
        "outcome": outcome,
        "status": locked_bu.connection_status,
        "reason": reason,
        "integration_results": integration_results,
    }


@transaction.atomic
def take_offline_entity(
    *,
    entity,
    entity_type: str,
    actor,
    mode: str = "auto",
    force_disconnect: bool = False,
    suspend_integrations: bool = True,
    comment: str = "",
    request=None,
) -> dict:
    """Take an individual Business Unit or entire Business Unit Group Offline with full audit and job tracking."""
    if entity_type == AuditEntityType.DOMAIN:
        raise ValidationError({"entity_type": "Domain cannot be taken Offline."})

    if entity_type == AuditEntityType.BUSINESS_UNIT:
        _ensure_domain_admin_access(actor, entity.domain)
        if entity.connection_status == ConnectionStatus.OFFLINE:
            raise ConflictError(f"Business unit '{entity.code}' is already Offline.")
        sweep_stale_sessions(domain=entity.domain)
        now = timezone.now()
        job = BUAOperationJob.objects.create(
            operation_type=OperationJobType.TAKE_OFFLINE,
            organization=entity.domain.organization,
            domain=entity.domain,
            group=entity.group,
            business_unit=entity,
            entity_type_snapshot=AuditEntityType.BUSINESS_UNIT,
            entity_code_snapshot=entity.code,
            entity_name_snapshot=entity.name,
            status=OperationJobStatus.RUNNING,
            stage="Disconnecting Business Unit",
            progress_percent=50,
            records_total=1,
            comment=(comment or "")[:255],
            requested_by=actor,
            started_at=now,
        )
        res = _disconnect_single_bu(
            bu=entity,
            actor=actor,
            mode=mode,
            force_disconnect=force_disconnect,
            suspend_integrations=suspend_integrations,
            comment=comment,
            request=request,
            job_id=job.id,
        )
        if res["outcome"] == "BLOCKED_OPERATORS":
            job.status = OperationJobStatus.FAILED
            job.error_details = res["reason"]
            job.completed_at = timezone.now()
            job.save()
            raise ActiveOperatorsBlockingOfflineError(
                len(_active_sessions_detail(entity.domain, bu=entity))
            )
        if res["outcome"] == "FAILED":
            job.status = OperationJobStatus.FAILED
            job.error_details = res["reason"]
            job.completed_at = timezone.now()
            job.save()
            raise ConflictError(res["reason"])

        job.records_processed = 1
        job.records_succeeded = 1
        job.progress_percent = 100
        job.status = OperationJobStatus.COMPLETED
        job.stage = "Completed" if res["status"] == ConnectionStatus.OFFLINE else "Draining Sessions (Going Offline)"
        job.result_summary_json = res
        job.completed_at = timezone.now()
        job.save()
        entity.refresh_from_db()
        return {"entity_status": entity.connection_status, "job_id": str(job.id), "unit_results": [res]}

    if entity_type == AuditEntityType.GROUP:
        _ensure_domain_admin_access(actor, entity.domain)
        sweep_stale_sessions(domain=entity.domain)
        locked_group = BusinessUnitGroup.objects.select_for_update().select_related("domain").get(pk=entity.pk)

        if BusinessUnitOperationLock.objects.filter(
            group=locked_group, is_active=True
        ).exclude(operation_type=OperationLockType.STATUS_DRAIN).exists():
            raise ConflictError(f"Group '{locked_group.name}' is locked by an active administrative operation.")

        now = timezone.now()
        units = list(locked_group.business_units.order_by("code"))
        job = BUAOperationJob.objects.create(
            operation_type=OperationJobType.TAKE_OFFLINE,
            organization=locked_group.domain.organization,
            domain=locked_group.domain,
            group=locked_group,
            entity_type_snapshot=AuditEntityType.GROUP,
            entity_code_snapshot=locked_group.code,
            entity_name_snapshot=locked_group.name,
            status=OperationJobStatus.RUNNING,
            stage="Disconnecting Group Units",
            progress_percent=50,
            records_total=len(units),
            comment=(comment or "")[:255],
            requested_by=actor,
            started_at=now,
        )

        unit_results = [
            _disconnect_single_bu(
                bu=u,
                actor=actor,
                mode=mode,
                force_disconnect=force_disconnect,
                suspend_integrations=suspend_integrations,
                comment=comment,
                request=request,
                job_id=job.id,
            )
            for u in units
        ]

        group_integ = []
        failed = [r for r in unit_results if r["outcome"] in ("FAILED", "BLOCKED_OPERATORS")]
        draining = [r for r in unit_results if r["outcome"] == "GOING_OFFLINE"]
        offline_done = [r for r in unit_results if r["outcome"] in ("OFFLINE", "ALREADY_OFFLINE")]

        prev_group_status = locked_group.connection_status
        if not failed and not draining:
            if suspend_integrations:
                for adapter in INTEGRATION_DISCONNECT_ADAPTERS:
                    group_integ.append(adapter.suspend(locked_group, actor=actor, comment=comment, request=request))
            locked_group.connection_status = ConnectionStatus.OFFLINE
            group_action = "GROUP_TAKEN_OFFLINE"
        elif draining and not failed:
            locked_group.connection_status = ConnectionStatus.GOING_OFFLINE
            group_action = "GROUP_GOING_OFFLINE"
        else:
            # Honest partial status: never falsely claim Group is Offline when any BU failed!
            locked_group.connection_status = (
                ConnectionStatus.GOING_OFFLINE if (draining or offline_done) else prev_group_status
            )
            group_action = "GROUP_PARTIAL_OFFLINE"

        action_comment = (
            (comment or "").strip()
            or f"Group Take Offline: {len(offline_done)} offline, {len(draining)} draining, {len(failed)} failed"
        )
        locked_group.last_action_code = group_action
        locked_group.last_action_at = timezone.now()
        locked_group.last_action_comment = action_comment[:255]
        locked_group.save(
            update_fields=[
                "connection_status",
                "last_action_code",
                "last_action_at",
                "last_action_comment",
                "updated_at",
            ]
        )

        job.records_processed = len(unit_results)
        job.records_succeeded = len(offline_done) + len(draining)
        job.records_failed = len(failed)
        job.progress_percent = 100
        job.status = OperationJobStatus.COMPLETED_WITH_ERRORS if failed else OperationJobStatus.COMPLETED
        job.stage = "Completed with Unit Errors" if failed else "Completed"
        job.result_summary_json = {
            "group_status": locked_group.connection_status,
            "unit_results": unit_results,
            "integration_results": group_integ,
        }
        job.completed_at = timezone.now()
        job.save()

        record_bua_audit(
            entity_type=AuditEntityType.GROUP,
            entity_id=str(locked_group.id),
            entity_code=locked_group.code,
            action_code=group_action,
            action_description=f"Group {locked_group.name} Take Offline ({locked_group.connection_status})",
            operator=actor,
            domain=locked_group.domain,
            previous_values={"connection_status": prev_group_status},
            new_values={
                "connection_status": locked_group.connection_status,
                "succeeded": len(offline_done) + len(draining),
                "failed": len(failed),
            },
            comment=action_comment,
            result=AuditResult.FAILURE if failed and not offline_done else AuditResult.SUCCESS,
            request=request,
            central_event=AuditEvent.BUA_STATUS_CHANGED,
            group_code_snapshot=locked_group.code,
            source_environment=_env_label(locked_group),
            post_action_status=locked_group.connection_status,
            operation_job_id=job.id,
        )

        return {
            "entity_status": locked_group.connection_status,
            "job_id": str(job.id),
            "succeeded_count": len(offline_done) + len(draining),
            "failed_count": len(failed),
            "unit_results": unit_results,
        }

    raise ValidationError({"entity_type": "Unsupported entity type."})


def evaluate_put_online_eligibility(bu: BusinessUnit) -> dict:
    """Validate all Section 8.1 preconditions before bringing a Business Unit Online."""
    sweep_expired_operation_locks(domain=bu.domain)
    reasons: list[str] = []

    if bu.connection_status == ConnectionStatus.ONLINE:
        reasons.append(f"Business unit '{bu.code}' is already Online.")
    elif bu.connection_status == ConnectionStatus.GOING_OFFLINE:
        reasons.append(
            f"Business unit '{bu.code}' is currently Going Offline and must complete disconnection before going Online."
        )

    if not bu.is_live_environment or bu.group.group_type != GroupType.LIVE:
        reasons.append(
            f"Business unit '{bu.code}' is in a {bu.group.get_group_type_display()} group and cannot be brought Online for operations."
        )

    if bu.group.connection_status != ConnectionStatus.ONLINE:
        reasons.append(
            f"Parent group '{bu.group.name}' is {bu.group.get_group_type_display()} ({bu.group.get_connection_status_display()}); bring the group Online first."
        )

    if bu.domain.connection_status != ConnectionStatus.ONLINE:
        reasons.append(f"Domain '{bu.domain.name}' is not Online.")

    if bu.sync_required or bu.domain.sync_required:
        reasons.append(
            f"Business unit '{bu.code}' requires Domain synchronization. Complete Business Unit Synchronization before bringing it Online."
        )

    locks = _active_locks_for_bu(bu)
    if locks:
        reasons.append(f"Blocked by active {locks[0].operation_type} operation lock.")

    jobs = _active_jobs_for_bu(bu, exclude_job_types=(OperationJobType.PUT_ONLINE,))
    if jobs:
        reasons.append(f"Blocked by active {jobs[0].operation_type} job ({jobs[0].status}).")

    cfg = get_or_create_bu_config(bu)
    if not cfg.v1_currency_code:
        reasons.append("Required Base Currency (Value 1) is not configured in Business Unit Setup.")
    else:
        currency_issues = validate_currency_readiness(bu, cfg)
        if currency_issues:
            reasons.extend(currency_issues)
        try:
            cfg.full_clean()
        except ValidationError as exc:
            reasons.append(exc.messages[0] if getattr(exc, "messages", None) else str(exc))

    return {
        "eligible": len(reasons) == 0,
        "reasons": reasons,
    }


def _activate_single_bu(
    *,
    bu: BusinessUnit,
    actor,
    comment: str,
    request,
    job_id,
) -> dict:
    locked_bu = BusinessUnit.objects.select_for_update().select_related("domain", "group").get(pk=bu.pk)
    eligibility = evaluate_put_online_eligibility(locked_bu)
    if not eligibility["eligible"]:
        return {
            "id": str(locked_bu.id),
            "code": locked_bu.code,
            "name": locked_bu.name,
            "outcome": "BLOCKED",
            "status": locked_bu.connection_status,
            "reasons": eligibility["reasons"],
        }

    now = timezone.now()
    prev_status = locked_bu.connection_status
    action_comment = (comment or "").strip() or f"Brought {locked_bu.code} Online"
    locked_bu.connection_status = ConnectionStatus.ONLINE
    locked_bu.last_action_code = "BROUGHT_ONLINE"
    locked_bu.last_action_at = now
    locked_bu.last_action_comment = action_comment[:255]
    locked_bu.save(
        update_fields=[
            "connection_status",
            "last_action_code",
            "last_action_at",
            "last_action_comment",
            "updated_at",
        ]
    )

    record_bua_audit(
        entity_type=AuditEntityType.BUSINESS_UNIT,
        entity_id=str(locked_bu.id),
        entity_code=locked_bu.code,
        action_code="BROUGHT_ONLINE",
        action_description=f"Brought Business Unit {locked_bu.code} Online",
        operator=actor,
        domain=locked_bu.domain,
        previous_values={"connection_status": prev_status},
        new_values={"connection_status": ConnectionStatus.ONLINE},
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_STATUS_CHANGED,
        group_code_snapshot=locked_bu.group.code,
        source_environment=_env_label(locked_bu.group),
        post_action_status=ConnectionStatus.ONLINE,
        operation_job_id=job_id,
    )

    return {
        "id": str(locked_bu.id),
        "code": locked_bu.code,
        "name": locked_bu.name,
        "outcome": "ONLINE",
        "status": ConnectionStatus.ONLINE,
        "reasons": [],
    }


@transaction.atomic
def put_online_entity(
    *,
    entity,
    entity_type: str,
    actor,
    business_unit_ids: list[str] | None = None,
    comment: str = "",
    request=None,
) -> dict:
    """Bring an eligible Live Business Unit or Live Group Online after strict validation."""
    if entity_type == AuditEntityType.DOMAIN:
        raise ValidationError({"entity_type": "Domain is always Online; manage groups and business units instead."})

    if entity_type == AuditEntityType.BUSINESS_UNIT:
        _ensure_domain_admin_access(actor, entity.domain)
        now = timezone.now()
        job = BUAOperationJob.objects.create(
            operation_type=OperationJobType.PUT_ONLINE,
            organization=entity.domain.organization,
            domain=entity.domain,
            group=entity.group,
            business_unit=entity,
            entity_type_snapshot=AuditEntityType.BUSINESS_UNIT,
            entity_code_snapshot=entity.code,
            entity_name_snapshot=entity.name,
            status=OperationJobStatus.RUNNING,
            stage="Validating Activation Preconditions",
            progress_percent=50,
            records_total=1,
            comment=(comment or "")[:255],
            requested_by=actor,
            started_at=now,
        )
        res = _activate_single_bu(bu=entity, actor=actor, comment=comment, request=request, job_id=job.id)
        if res["outcome"] != "ONLINE":
            job.status = OperationJobStatus.FAILED
            job.error_details = " ".join(res["reasons"])
            job.completed_at = timezone.now()
            job.save()
            raise ConflictError(" ".join(res["reasons"]))

        job.records_processed = 1
        job.records_succeeded = 1
        job.progress_percent = 100
        job.status = OperationJobStatus.COMPLETED
        job.stage = "Completed"
        job.result_summary_json = res
        job.completed_at = timezone.now()
        job.save()
        entity.refresh_from_db()
        return {"entity_status": entity.connection_status, "job_id": str(job.id), "unit_results": [res]}

    if entity_type == AuditEntityType.GROUP:
        _ensure_domain_admin_access(actor, entity.domain)
        locked_group = BusinessUnitGroup.objects.select_for_update().select_related("domain").get(pk=entity.pk)

        if locked_group.group_type != GroupType.LIVE:
            raise ConflictError(
                f"{locked_group.get_group_type_display()} group '{locked_group.name}' cannot be brought Online for normal ERP operations."
            )
        if locked_group.domain.connection_status != ConnectionStatus.ONLINE:
            raise ConflictError(f"Domain '{locked_group.domain.name}' must be Online first.")
        if BusinessUnitOperationLock.objects.filter(group=locked_group, is_active=True).exists():
            raise ConflictError(f"Group '{locked_group.name}' is locked by an active operation.")

        units_qs = locked_group.business_units.order_by("code")
        if business_unit_ids is not None:
            units_qs = units_qs.filter(id__in=business_unit_ids)
        target_units = list(units_qs)

        if locked_group.connection_status == ConnectionStatus.ONLINE:
            if business_unit_ids is not None and len(business_unit_ids) == 0:
                raise ConflictError(
                    f"Group '{locked_group.name}' is already Online and no business units were selected."
                )
            if not any(u.connection_status != ConnectionStatus.ONLINE for u in target_units):
                raise ConflictError(
                    f"Group '{locked_group.name}' and the selected business units are already Online."
                )

        now = timezone.now()
        prev_status = locked_group.connection_status
        action_comment = (comment or "").strip() or f"Brought group {locked_group.code} Online"
        locked_group.connection_status = ConnectionStatus.ONLINE
        locked_group.last_action_code = "BROUGHT_ONLINE"
        locked_group.last_action_at = now
        locked_group.last_action_comment = action_comment[:255]
        locked_group.save(
            update_fields=[
                "connection_status",
                "last_action_code",
                "last_action_at",
                "last_action_comment",
                "updated_at",
            ]
        )

        job = BUAOperationJob.objects.create(
            operation_type=OperationJobType.PUT_ONLINE,
            organization=locked_group.domain.organization,
            domain=locked_group.domain,
            group=locked_group,
            entity_type_snapshot=AuditEntityType.GROUP,
            entity_code_snapshot=locked_group.code,
            entity_name_snapshot=locked_group.name,
            status=OperationJobStatus.RUNNING,
            stage="Bringing Eligible Units Online",
            progress_percent=50,
            records_total=len(target_units),
            comment=action_comment[:255],
            requested_by=actor,
            started_at=now,
        )

        unit_results = [
            _activate_single_bu(bu=u, actor=actor, comment=comment, request=request, job_id=job.id)
            for u in target_units
        ]
        succeeded = [r for r in unit_results if r["outcome"] == "ONLINE"]
        blocked = [r for r in unit_results if r["outcome"] != "ONLINE"]

        job.records_processed = len(unit_results)
        job.records_succeeded = len(succeeded)
        job.records_excluded = len(blocked)
        job.progress_percent = 100
        job.status = (
            OperationJobStatus.COMPLETED_WITH_EXCLUSIONS
            if blocked
            else OperationJobStatus.COMPLETED
        )
        job.stage = "Completed with Blocked Units" if blocked else "Completed"
        job.result_summary_json = {
            "group_status": locked_group.connection_status,
            "unit_results": unit_results,
        }
        job.completed_at = timezone.now()
        job.save()

        record_bua_audit(
            entity_type=AuditEntityType.GROUP,
            entity_id=str(locked_group.id),
            entity_code=locked_group.code,
            action_code="BROUGHT_ONLINE",
            action_description=f"Group {locked_group.name} Put Online ({len(succeeded)} online, {len(blocked)} skipped)",
            operator=actor,
            domain=locked_group.domain,
            previous_values={"connection_status": prev_status},
            new_values={
                "connection_status": locked_group.connection_status,
                "online_units": [r["code"] for r in succeeded],
                "blocked_units": [r["code"] for r in blocked],
            },
            comment=action_comment,
            request=request,
            central_event=AuditEvent.BUA_STATUS_CHANGED,
            group_code_snapshot=locked_group.code,
            source_environment=_env_label(locked_group),
            post_action_status=ConnectionStatus.ONLINE,
            operation_job_id=job.id,
        )

        return {
            "entity_status": locked_group.connection_status,
            "job_id": str(job.id),
            "succeeded_count": len(succeeded),
            "blocked_count": len(blocked),
            "unit_results": unit_results,
        }

    raise ValidationError({"entity_type": "Unsupported entity type."})


# ── Section 8.4 & 8.5: Operator Default BU Fallback & All-Groups-Offline ─────


def get_operator_session_context(*, user, domain: Domain) -> dict:
    """
    Evaluate an operator's default Business Unit, usable Online fallback choices,
    and controlled all-groups-offline continuation vs logout state.
    """
    pref = OperatorPreference.objects.select_related("default_business_unit", "default_business_unit__group").filter(
        user=user
    ).first()
    default_bu = pref.default_business_unit if pref else None

    scoped_units = list(
        scope_business_units_for_user(user, domain=domain)
        .filter(group__group_type=GroupType.LIVE, group__connection_status=ConnectionStatus.ONLINE, connection_status=ConnectionStatus.ONLINE)
        .order_by("group__name", "code")
    )

    available_online = []
    unready_reasons = []
    for u in scoped_units:
        decision = evaluate_user_bu_access(user, u, write=False)
        if decision["allowed"]:
            available_online.append(
                {
                    "id": str(u.id),
                    "code": u.code,
                    "name": u.name,
                    "group_name": u.group.name,
                    "read_only": decision["read_only"],
                }
            )
        else:
            for r in decision["reasons"]:
                if r not in unready_reasons:
                    unready_reasons.append(r)

    default_usable = False
    fallback_required = False
    fallback_reason = ""

    if default_bu is None or default_bu.domain_id != domain.id:
        fallback_required = bool(default_bu is not None)
        if default_bu is not None and default_bu.domain_id != domain.id:
            fallback_reason = "Configured default business unit belongs to another organization Domain."
    else:
        decision = evaluate_user_bu_access(user, default_bu, write=False)
        if decision["allowed"]:
            default_usable = True
        else:
            fallback_required = True
            fallback_reason = " ".join(decision["reasons"])

    all_units_offline = len(scoped_units) == 0
    all_online_unready = len(scoped_units) > 0 and len(available_online) == 0
    is_admin = is_bua_admin(user)

    if all_units_offline:
        if is_admin:
            banner = (
                "All Business Unit Groups / Business Units in this Domain are currently Offline. "
                "As a Business Unit Administrator, you may continue in Business Unit Administration or sign out."
            )
        else:
            banner = (
                "All Business Units you are authorized to access are currently Offline. "
                "Normal ERP operations are suspended; please sign out or contact your system administrator."
            )
    elif all_online_unready:
        unit_codes = ", ".join(u.code for u in scoped_units[:5])
        reason_detail = f" ({unready_reasons[0]})" if unready_reasons else ""
        if is_admin:
            banner = (
                f"Live Business Unit(s) ({unit_codes}) are Online, but none are operationally ready yet{reason_detail} "
                "Complete Business Unit Setup before entering operational ERP modules."
            )
        else:
            banner = (
                f"Business Unit(s) ({unit_codes}) are Online, but none are currently ready for operational entry{reason_detail} "
                "Please sign out or contact your system administrator."
            )
    elif fallback_required:
        banner = f"{fallback_reason} Select an available Online Business Unit below."
    else:
        banner = ""

    return {
        "domain_id": str(domain.id),
        "domain_name": domain.name,
        "default_business_unit": (
            {
                "id": str(default_bu.id),
                "code": default_bu.code,
                "name": default_bu.name,
                "status": default_bu.connection_status,
                "group_name": default_bu.group.name,
                "usable": default_usable,
            }
            if default_bu and default_bu.domain_id == domain.id
            else None
        ),
        "default_usable": default_usable,
        "fallback_required": fallback_required,
        "fallback_reason": fallback_reason,
        "available_online_units": available_online,
        "all_units_offline": all_units_offline,
        "all_online_unready": all_online_unready,
        "can_enter_operations": len(available_online) > 0,
        "can_continue_in_bua": is_admin,
        "banner_message": banner,
    }


@transaction.atomic
def set_operator_default_business_unit(*, user, domain: Domain, business_unit_id: str | None) -> dict:
    """Persist the authenticated operator's default Business Unit selection cleanly."""
    if not business_unit_id:
        OperatorPreference.objects.update_or_create(user=user, defaults={"default_business_unit": None})
        return get_operator_session_context(user=user, domain=domain)

    bu = scope_business_units_for_user(user, domain=domain).filter(id=business_unit_id).first()
    if bu is None:
        if BusinessUnit.objects.filter(id=business_unit_id).exists():
            raise PermissionDenied("You are not authorized to select this Business Unit as default.")
        raise ValidationError({"business_unit_id": "Business unit not found."})

    if bu.group.group_type != GroupType.LIVE:
        raise ValidationError({"business_unit_id": "Only Live Business Units can be selected as operational default."})

    OperatorPreference.objects.update_or_create(user=user, defaults={"default_business_unit": bu})
    return get_operator_session_context(user=user, domain=domain)
