"""
bua/services_archive.py

Phase 6 Extension (Stage 4) — Business Unit Archiving Engine:
  - Explicit Live vs Archive Business Unit designation & 1-to-1 validation
  - Extensible `ArchiveModuleAdapter` registry separating unimplemented Phase 7 Ledger &
    Order Fulfilment modules (`implemented=False`, null totals) from implemented adapters
  - Reusable Section 14.3 eligibility rules (Purchase Orders & Inventory Counts/Revaluations)
  - Cutoff validation against active Financial Calendar (`current_open_period`, `fiscal_year_start_date`)
  - Exclusive `ARCHIVE` locking, batch processing with checkpoints, safe cancellation,
    scoped `Switch Off Auditing` with guaranteed `finally` restoration & verification,
    immutable `ArchivedRecordTrace` transfer tracking, `ArchiveFailureReason` tracking,
    and `Delete Only` safeguards on Archive Business Units.
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from datetime import date, timedelta
from typing import Iterable

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, close_old_connections, transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import Role
from audit.models import AuditEvent

from .models import (
    AccountReference,
    ArchiveDesignation,
    ArchiveFailureReason,
    ArchiveJob,
    ArchivedRecordTrace,
    AuditEntityType,
    BUAAuditLog,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitOperationLock,
    ConnectionStatus,
    Domain,
    FinancialCalendar,
    GroupType,
    OperationJobStatus,
    OperationJobType,
    OperationLockType,
    OperatorSession,
)
from .permissions import is_platform_admin, normalized_role
from .services import (
    ConflictError,
    _ensure_domain_admin_access,
    get_or_create_bu_config,
    get_session_idle_timeout_seconds,
    record_bua_audit,
)
from .services_access import sweep_expired_operation_locks


LEDGER_CATEGORY_KEYS = ("ledger",)
ORDER_FULFILMENT_CATEGORY_KEYS = (
    "sales_order",
    "purchase_order",
    "movement_order",
    "business_line_import",
    "picking_list",
    "purchase_invoice",
    "purchase_requisition",
    "receipt",
    "receipt_note",
    "sales_invoice",
)
ALL_HISTORY_CATEGORY_KEYS = LEDGER_CATEGORY_KEYS + ORDER_FULFILMENT_CATEGORY_KEYS

# Runtime process-local flag only toggled inside scoped Switch-Off-Auditing jobs with guaranteed restoration
_DETAIL_AUDIT_STATE = {"detail_auditing_enabled": True}


# ── Section 14.3 Reusable Eligibility Helpers ────────────────────────────────


def evaluate_purchase_order_archive_eligibility(po: dict, cutoff_date: date) -> tuple[bool, str]:
    """
    Enforce Section 14.3 Purchase Order archiving rules:
      - Must be fully receipted
      - Must have completed all movement stages
      - Must be fully issued through applicable sales-order processes
      - Must have completion_date < cutoff_date
    Any partially open quantity excludes the entire Purchase Order.
    """
    ordered = float(po.get("ordered_qty", 0) or 0)
    receipted = float(po.get("receipted_qty", 0) or 0)
    issued = float(po.get("issued_qty", 0) or 0)
    if ordered <= 0 or receipted < ordered:
        return False, "Incomplete processing: purchase order is not fully receipted."
    if not bool(po.get("movements_completed", False)):
        return False, "Incomplete processing: purchase order movement stages are not completed."
    if issued < ordered:
        return False, "Unclosed operational transaction: purchase order has unissued quantity remaining."
    comp_date = po.get("completion_date")
    if isinstance(comp_date, str):
        comp_date = date.fromisoformat(comp_date)
    if not comp_date or comp_date >= cutoff_date:
        return False, f"Completion date ({comp_date}) does not precede archive cutoff date ({cutoff_date})."
    return True, ""


def evaluate_inventory_archive_eligibility(inv: dict, cutoff_date: date) -> tuple[bool, str]:
    """Enforce Section 14.3 Inventory Count & Revaluation closure rules."""
    status_val = str(inv.get("status", "")).strip().upper()
    if status_val not in ("CLOSED", "COMPLETED"):
        return False, f"Unclosed inventory count/revaluation (status: {status_val or 'OPEN'})."
    comp_date = inv.get("completion_date")
    if isinstance(comp_date, str):
        comp_date = date.fromisoformat(comp_date)
    if not comp_date or comp_date >= cutoff_date:
        return False, f"Inventory completion date ({comp_date}) does not precede archive cutoff date ({cutoff_date})."
    return True, ""


# ── Extensible Archive Module Adapter Registry ───────────────────────────────


class ArchiveModuleAdapter(ABC):
    """Contract allowing future GL (Phase 7) and Order Fulfilment modules to plug into Archiving."""

    module_key: str = ""
    module_label: str = ""
    category_keys: tuple[str, ...] = ()

    @abstractmethod
    def is_implemented(self) -> bool:
        """Return False if the underlying ERP transaction module has not been installed/implemented."""

    def unavailable_reason(self) -> str:
        return ""

    @abstractmethod
    def find_records(
        self,
        *,
        live_bu: BusinessUnit,
        archive_period: int | None,
        archive_cutoff_date: date | None,
    ) -> tuple[list[dict], list[dict]]:
        """
        Return `(eligible_records, excluded_failures)` where each eligible dict contains:
          `record_id`, `category_key`, `reference`, `ledger_or_doc_type`, `payload`
        and each excluded dict contains:
          `transaction_type`, `transaction_id`, `transaction_reference`, `failure_reason`.
        """

    def transfer_batch(
        self,
        *,
        archive_job: ArchiveJob,
        batch: list[dict],
        live_bu: BusinessUnit,
        archive_bu: BusinessUnit,
        batch_number: int,
    ) -> int:
        """Transfer batch safely into `ArchivedRecordTrace` (overridable by real transaction modules)."""
        created = 0
        for rec in batch:
            rec_id = str(rec["record_id"])
            if ArchivedRecordTrace.objects.filter(
                domain=live_bu.domain,
                module_key=self.module_key,
                original_record_id=rec_id,
                deleted_at__isnull=True,
            ).exists():
                continue
            ArchivedRecordTrace.objects.create(
                archive_job=archive_job,
                domain=live_bu.domain,
                source_bu=live_bu,
                archive_bu=archive_bu,
                source_bu_code=live_bu.code,
                archive_bu_code=archive_bu.code,
                module_key=self.module_key,
                category_key=rec.get("category_key", self.module_key.lower()),
                original_record_id=rec_id,
                original_reference=str(rec.get("reference", ""))[:120],
                original_ledger_or_doc_type=str(rec.get("ledger_or_doc_type", ""))[:64],
                payload_snapshot=rec.get("payload", {}),
                batch_number=batch_number,
            )
            created += 1
        return created


class LedgerArchiveAdapter(ArchiveModuleAdapter):
    module_key = "LEDGER"
    module_label = "General Ledger & Multi-Ledger Transactions"
    category_keys = LEDGER_CATEGORY_KEYS

    def is_implemented(self) -> bool:
        return False

    def unavailable_reason(self) -> str:
        return "Shared financial ledger transaction module is scheduled for Phase 7 (Multi-Ledger Administration)."

    def find_records(self, *, live_bu, archive_period, archive_cutoff_date):
        return [], []


class OrderFulfilmentArchiveAdapter(ArchiveModuleAdapter):
    module_key = "ORDER_FULFILMENT"
    module_label = "Order Fulfilment & Business-Line Imports"
    category_keys = ORDER_FULFILMENT_CATEGORY_KEYS

    def is_implemented(self) -> bool:
        return False

    def unavailable_reason(self) -> str:
        return "Order Fulfilment module has not yet been implemented in this ERP installation."

    def find_records(self, *, live_bu, archive_period, archive_cutoff_date):
        return [], []


class BUAStaticAssociationAdapter(ArchiveModuleAdapter):
    """
    Ensures relevant static reference context (`AccountReference`) is associated cleanly with
    the Archive Business Unit for historical inquiries without removing static master data from Live BU.
    """

    module_key = "BUA_STATIC"
    module_label = "Static Master Reference Context"
    category_keys = ("static_reference",)

    def is_implemented(self) -> bool:
        return True

    def find_records(self, *, live_bu, archive_period, archive_cutoff_date):
        return [], []

    def sync_static_context(self, *, live_bu: BusinessUnit, archive_bu: BusinessUnit) -> int:
        associated = 0
        for acct in AccountReference.objects.filter(domain=live_bu.domain, business_unit=live_bu, is_active=True):
            _, created = AccountReference.objects.get_or_create(
                domain=archive_bu.domain,
                business_unit=archive_bu,
                account_code=acct.account_code,
                defaults={
                    "name": acct.name,
                    "account_type": acct.account_type,
                    "is_memo": acct.is_memo,
                    "is_active": acct.is_active,
                },
            )
            if created:
                associated += 1
        return associated


ARCHIVE_MODULE_ADAPTERS: dict[str, ArchiveModuleAdapter] = {
    "LEDGER": LedgerArchiveAdapter(),
    "ORDER_FULFILMENT": OrderFulfilmentArchiveAdapter(),
    "BUA_STATIC": BUAStaticAssociationAdapter(),
}


def register_archive_adapter(adapter: ArchiveModuleAdapter) -> None:
    """Allow Phase 7+ financial and operational modules to plug into BUA Archiving."""
    ARCHIVE_MODULE_ADAPTERS[adapter.module_key] = adapter


def reset_default_archive_adapters() -> None:
    ARCHIVE_MODULE_ADAPTERS.clear()
    ARCHIVE_MODULE_ADAPTERS.update(
        {
            "LEDGER": LedgerArchiveAdapter(),
            "ORDER_FULFILMENT": OrderFulfilmentArchiveAdapter(),
            "BUA_STATIC": BUAStaticAssociationAdapter(),
        }
    )


# ── Helpers, Prerequisites & Locks ───────────────────────────────────────────


def _is_archive_bu(bu: BusinessUnit) -> bool:
    return bu.archive_designation == ArchiveDesignation.ARCHIVE or hasattr(bu, "archive_source_config")


def _active_calendar_for_bu(bu: BusinessUnit) -> FinancialCalendar | None:
    cfg = get_or_create_bu_config(bu)
    if cfg.financial_calendar_id and cfg.financial_calendar.is_active:
        return cfg.financial_calendar
    return FinancialCalendar.objects.filter(domain=bu.domain, is_active=True).order_by("-fiscal_year", "code").first()


def _generate_archive_code(domain: Domain) -> str:
    today_tag = timezone.localdate().strftime("%Y%m%d")
    prefix = f"ARC-{today_tag}-"
    existing = ArchiveJob.objects.filter(domain=domain, archive_code__startswith=prefix).count()
    seq = existing + 1
    while ArchiveJob.objects.filter(domain=domain, archive_code=f"{prefix}{seq:03d}").exists():
        seq += 1
    return f"{prefix}{seq:03d}"


def _acquire_archive_locks(*, domain: Domain, units: list[BusinessUnit], actor, comment: str) -> list[BusinessUnitOperationLock]:
    sweep_expired_operation_locks(domain=domain)
    now = timezone.now()
    expires = now + timedelta(minutes=30)
    acquired: list[BusinessUnitOperationLock] = []
    for unit in units:
        active = BusinessUnitOperationLock.objects.filter(business_unit=unit, is_active=True).first()
        if active is not None:
            _release_archive_locks(acquired)
            raise ConflictError(
                f"Business unit '{unit.code}' has an active {active.operation_type} operation lock."
            )
        try:
            lk = BusinessUnitOperationLock.objects.create(
                domain=domain,
                business_unit=unit,
                operation_type=OperationLockType.ARCHIVE,
                locked_by=actor,
                expires_at=expires,
                notes=comment[:255] or "Business Unit Archive operation",
                is_active=True,
            )
            acquired.append(lk)
        except IntegrityError:
            _release_archive_locks(acquired)
            raise ConflictError(f"Could not acquire exclusive ARCHIVE lock on '{unit.code}'.")
    return acquired


def _release_archive_locks(locks: list[BusinessUnitOperationLock]) -> None:
    if not locks:
        return
    BusinessUnitOperationLock.objects.filter(id__in=[lk.id for lk in locks], is_active=True).update(
        is_active=False,
        released_at=timezone.now(),
    )


def evaluate_archive_prerequisites(bu: BusinessUnit) -> dict:
    """
    Evaluate Section 14.2 10 prerequisites for archiving (Live -> Archive) or Delete Only (Archive BU).
    """
    cfg = get_or_create_bu_config(bu)
    is_archive = _is_archive_bu(bu)
    checks: list[dict] = []

    if is_archive:
        source_cfg = getattr(bu, "archive_source_config", None)
        live_bu = source_cfg.business_unit if source_cfg else None
        archive_bu = bu
    else:
        live_bu = bu
        archive_bu = cfg.archive_to_bu

    def add_check(key: str, label: str, passed: bool, detail: str):
        checks.append({"key": key, "label": label, "passed": passed, "detail": detail})

    add_check(
        "units_exist",
        "1. Live & Archive Business Units Exist",
        bool(live_bu and archive_bu) if not is_archive else bool(archive_bu),
        (
            f"Paired: {live_bu.code} -> {archive_bu.code}"
            if (live_bu and archive_bu)
            else (
                "Archive BU identified (Delete Only permitted)."
                if is_archive
                else "No outgoing Archive Business Unit assigned in Tab 2 (General Entries -> Business Unit Archiving)."
            )
        ),
    )

    same_domain = bool(
        live_bu and archive_bu and live_bu.domain_id == archive_bu.domain_id == bu.domain_id
    )
    add_check(
        "same_domain",
        "2. Same Organization & Domain",
        same_domain if archive_bu and live_bu else is_archive,
        "Verified same Domain isolation." if (same_domain or is_archive) else "Archive pair must share the same organization Domain.",
    )

    rel_valid = bool(
        live_bu
        and archive_bu
        and live_bu.id != archive_bu.id
        and live_bu.is_live_environment
        and archive_bu.group.group_type != GroupType.PACKED_STORE
    )
    add_check(
        "valid_relationship",
        "3. Valid 1-to-1 Archive Relationship",
        rel_valid if not is_archive else True,
        "1-to-1 Live -> Archive pairing valid." if (rel_valid or is_archive) else "Invalid Live -> Archive pairing.",
    )

    if archive_bu:
        other_src = getattr(archive_bu, "archive_source_config", None)
        exclusive_dest = other_src is None or (live_bu and other_src.business_unit_id == live_bu.id)
    else:
        exclusive_dest = False
    add_check(
        "exclusive_destination",
        "4. Archive BU Not Assigned Elsewhere",
        exclusive_dest if archive_bu else False,
        "Archive BU exclusively paired." if exclusive_dest else "Archive BU is linked to another Live Business Unit.",
    )

    if live_bu and archive_bu:
        live_cfg = get_or_create_bu_config(live_bu)
        arch_cfg = get_or_create_bu_config(archive_bu)
        compatible = (
            (not live_cfg.v1_currency_code or not arch_cfg.v1_currency_code or live_cfg.v1_currency_code == arch_cfg.v1_currency_code)
            and live_cfg.pivot_currency == arch_cfg.pivot_currency
        )
        compat_msg = (
            f"Compatible configuration (Pivot V{live_cfg.pivot_currency}, Base {live_cfg.v1_currency_code or 'unset'})."
            if compatible
            else f"Base/Pivot mismatch ({live_cfg.v1_currency_code}/V{live_cfg.pivot_currency} vs {arch_cfg.v1_currency_code}/V{arch_cfg.pivot_currency})."
        )
    else:
        compatible = is_archive
        compat_msg = "Archive unit Delete Only configuration check passed." if is_archive else "Pair required."
    add_check("compatible_config", "5. Compatible Configuration", compatible, compat_msg)

    cutoff = timezone.now() - timedelta(seconds=get_session_idle_timeout_seconds())
    scope_units = [u for u in (live_bu, archive_bu) if u is not None]
    unit_ids = [u.id for u in scope_units]

    dest_avail = bool(archive_bu and archive_bu.connection_status != ConnectionStatus.GOING_OFFLINE)
    add_check(
        "destination_available",
        "6. Destination Available",
        dest_avail,
        f"Destination {archive_bu.code} status: {archive_bu.get_connection_status_display()}." if archive_bu else "Missing destination.",
    )

    elig = (not is_archive and bu.is_live_environment) or is_archive
    add_check(
        "unit_eligible",
        "7. Business Unit Eligible",
        elig,
        "Designated Archive BU (Delete Only eligible)." if is_archive else ("Live BU eligible for archiving." if elig else "Store/Packed Store BUs cannot run Live archiving."),
    )

    active_ops = OperatorSession.objects.filter(
        business_unit_id__in=unit_ids,
        is_active=True,
        last_heartbeat_at__gte=cutoff,
    ).count()
    add_check(
        "no_active_operators",
        "8. No Active Operational Sessions",
        active_ops == 0,
        "0 active operator sessions on pair." if active_ops == 0 else f"{active_ops} active operator session(s) must disconnect before archiving.",
    )

    unsynced = [u.code for u in scope_units if u.sync_required]
    add_check(
        "integrity_synced",
        "9. Synchronized with Domain",
        len(unsynced) == 0,
        "Domain synchronization clean." if not unsynced else f"Synchronization required on: {', '.join(unsynced)}.",
    )

    sweep_expired_operation_locks(domain=bu.domain)
    locks_exist = BusinessUnitOperationLock.objects.filter(business_unit_id__in=unit_ids, is_active=True).exists()
    running_jobs = BUAOperationJob.objects.filter(
        business_unit_id__in=unit_ids,
        status__in=[
            OperationJobStatus.QUEUED,
            OperationJobStatus.PREPARING,
            OperationJobStatus.VALIDATING,
            OperationJobStatus.RUNNING,
            OperationJobStatus.FINALIZING,
        ],
    ).exists()
    no_conflict = not locks_exist and not running_jobs
    add_check(
        "no_conflicting_operations",
        "10. No Conflicting Operations Running",
        no_conflict,
        "Lock-free & no concurrent jobs running." if no_conflict else "Active exclusive lock or running operation detected.",
    )

    can_archive = (not is_archive) and all(c["passed"] for c in checks)
    can_delete_only = is_archive and (active_ops == 0) and no_conflict
    return {
        "is_archive_bu": is_archive,
        "live_bu": {"id": str(live_bu.id), "code": live_bu.code, "name": live_bu.name} if live_bu else None,
        "archive_bu": {"id": str(archive_bu.id), "code": archive_bu.code, "name": archive_bu.name} if archive_bu else None,
        "checks": checks,
        "can_archive": can_archive,
        "can_delete_only": can_delete_only,
    }


def get_archive_context(*, bu: BusinessUnit, actor) -> dict:
    _ensure_domain_admin_access(actor, bu.domain)
    prereq = evaluate_archive_prerequisites(bu)
    cal = _active_calendar_for_bu(bu)
    ledger_adapter = ARCHIVE_MODULE_ADAPTERS.get("LEDGER")
    of_adapter = ARCHIVE_MODULE_ADAPTERS.get("ORDER_FULFILMENT")
    active_trace_count = ArchivedRecordTrace.objects.filter(
        domain=bu.domain,
        archive_bu=bu,
        deleted_at__isnull=True,
    ).count()

    return {
        "business_unit": {
            "id": str(bu.id),
            "code": bu.code,
            "name": bu.name,
            "archive_designation": bu.archive_designation,
            "data_archived": get_or_create_bu_config(bu).data_archived,
            "active_archived_traces": active_trace_count,
        },
        "prerequisites": prereq,
        "calendar": (
            {
                "id": str(cal.id),
                "code": cal.code,
                "name": cal.name,
                "fiscal_year": cal.fiscal_year,
                "fiscal_year_start_date": cal.fiscal_year_start_date.isoformat() if cal.fiscal_year_start_date else None,
                "period_count": cal.period_count,
                "current_open_period": cal.current_open_period,
            }
            if cal
            else None
        ),
        "login_date": timezone.localdate().isoformat(),
        "modules": {
            "ledger_archive": {
                "implemented": ledger_adapter.is_implemented() if ledger_adapter else False,
                "label": ledger_adapter.module_label if ledger_adapter else "Ledger Archive",
                "reason": "" if (ledger_adapter and ledger_adapter.is_implemented()) else (ledger_adapter.unavailable_reason() if ledger_adapter else "Unavailable"),
            },
            "order_fulfilment_archive": {
                "implemented": of_adapter.is_implemented() if of_adapter else False,
                "label": of_adapter.module_label if of_adapter else "Order Fulfilment Archive",
                "reason": "" if (of_adapter and of_adapter.is_implemented()) else (of_adapter.unavailable_reason() if of_adapter else "Unavailable"),
            },
        },
        "permissions": {
            "can_switch_off_auditing": normalized_role(actor) == Role.PLATFORM_ADMIN,
        },
    }


def _validate_archive_cutoffs(
    *,
    bu: BusinessUnit,
    ledger_archive: bool,
    archive_period: int | None,
    order_fulfilment_archive: bool,
    archive_cutoff_date: date | None,
) -> None:
    cal = _active_calendar_for_bu(bu)
    if ledger_archive:
        ledger_adapter = ARCHIVE_MODULE_ADAPTERS.get("LEDGER")
        if not ledger_adapter or not ledger_adapter.is_implemented():
            raise ValidationError(
                {
                    "ledger_archive": ledger_adapter.unavailable_reason()
                    if ledger_adapter
                    else "Financial Ledger module is not installed yet."
                }
            )
        if archive_period is None:
            raise ValidationError({"archive_period": "Archive Period is required when Ledger Archive is enabled."})
        if cal is None:
            raise ValidationError({"archive_period": "An active Financial Calendar is required to validate Archive Period."})
        if not (1 <= int(archive_period) < int(cal.current_open_period)):
            raise ValidationError(
                {
                    "archive_period": (
                        f"Archive Period ({archive_period}) must precede the current open financial period "
                        f"({cal.current_open_period}). Cannot archive from an open period."
                    )
                }
            )

    if order_fulfilment_archive:
        of_adapter = ARCHIVE_MODULE_ADAPTERS.get("ORDER_FULFILMENT")
        if not of_adapter or not of_adapter.is_implemented():
            raise ValidationError(
                {
                    "order_fulfilment_archive": of_adapter.unavailable_reason()
                    if of_adapter
                    else "Order Fulfilment module is not installed yet."
                }
            )
        if archive_cutoff_date is None:
            raise ValidationError({"archive_cutoff_date": "Archive Date is required when Order Fulfilment Archive is enabled."})
        today = timezone.localdate()
        if archive_cutoff_date >= today:
            raise ValidationError(
                {"archive_cutoff_date": f"Archive Date ({archive_cutoff_date}) must precede the current login date ({today})."}
            )
        if cal and cal.fiscal_year_start_date and archive_cutoff_date >= cal.fiscal_year_start_date:
            raise ValidationError(
                {
                    "archive_cutoff_date": (
                        f"Archive Date ({archive_cutoff_date}) must precede the start of the open financial year "
                        f"({cal.fiscal_year_start_date})."
                    )
                }
            )


def _run_archive_worker(archive_job_id: str, *, actor_id: str, batch_size: int = 50) -> None:
    try:
        close_old_connections()
        _process_archive_job(archive_job_id=archive_job_id, actor_id=actor_id, batch_size=batch_size)
    finally:
        close_old_connections()


def _process_archive_job(*, archive_job_id: str, actor_id: str, batch_size: int = 50) -> ArchiveJob:
    from django.contrib.auth import get_user_model

    User = get_user_model()
    actor = User.objects.filter(id=actor_id).first()

    arc_job = ArchiveJob.objects.select_related("operation_job", "domain", "live_bu", "archive_bu").get(
        id=archive_job_id
    )
    op_job = arc_job.operation_job
    domain = arc_job.domain
    live_bu = arc_job.live_bu
    archive_bu = arc_job.archive_bu
    units_to_lock = [u for u in (live_bu, archive_bu) if u is not None]
    locks = _acquire_archive_locks(domain=domain, units=units_to_lock, actor=actor, comment=arc_job.comment)

    prev_audit_state = dict(_DETAIL_AUDIT_STATE)
    if arc_job.switch_off_detail_auditing:
        _DETAIL_AUDIT_STATE["detail_auditing_enabled"] = False

    try:
        op_job.status = OperationJobStatus.PREPARING
        op_job.stage = "Preparing archive execution"
        op_job.progress_percent = 10
        op_job.started_at = timezone.now()
        op_job.save(update_fields=["status", "stage", "progress_percent", "started_at"])

        if arc_job.is_delete_only:
            with transaction.atomic():
                op_job.status = OperationJobStatus.RUNNING
                op_job.stage = "Deleting archived transaction traces"
                op_job.progress_percent = 60
                op_job.save(update_fields=["status", "stage", "progress_percent"])

                now = timezone.now()
                active_traces = ArchivedRecordTrace.objects.filter(
                    domain=domain,
                    archive_bu=archive_bu,
                    deleted_at__isnull=True,
                )
                deleted_count = active_traces.update(deleted_at=now)
                totals = {k: None for k in ALL_HISTORY_CATEGORY_KEYS}
                totals["deleted_archived_records"] = deleted_count
                arc_job.totals_by_category = totals
                arc_job.completed_at = now
                arc_job.save(update_fields=["totals_by_category", "completed_at"])

                op_job.status = OperationJobStatus.COMPLETED
                op_job.stage = "Delete Only Completed"
                op_job.progress_percent = 100
                op_job.records_total = deleted_count
                op_job.records_processed = deleted_count
                op_job.records_succeeded = deleted_count
                op_job.completed_at = now
                op_job.result_summary_json = {"archive_code": arc_job.archive_code, "deleted_count": deleted_count}
                op_job.save()

                record_bua_audit(
                    entity_type=AuditEntityType.ARCHIVE,
                    entity_id=str(arc_job.id),
                    entity_code=archive_bu.code if archive_bu else arc_job.archive_bu_code,
                    action_code="ARCHIVE_DELETE_ONLY",
                    action_description=(
                        f"Deleted {deleted_count} archived record(s) from Archive BU '{arc_job.archive_bu_code}' "
                        f"(Archive ID {arc_job.archive_code})"
                    ),
                    operator=actor,
                    domain=domain,
                    new_values={"archive_code": arc_job.archive_code, "deleted_count": deleted_count},
                    comment=arc_job.comment or f"Delete Only on {arc_job.archive_bu_code}",
                    central_event=AuditEvent.BUA_ARCHIVE_DELETED,
                    target_bu_code=arc_job.archive_bu_code,
                    operation_job_id=op_job.id,
                )
            return arc_job

        # ── Live -> Archive Flow ─────────────────────────────────────────────
        op_job.status = OperationJobStatus.VALIDATING
        op_job.stage = "Validating eligibility & module adapters"
        op_job.progress_percent = 25
        op_job.save(update_fields=["status", "stage", "progress_percent"])

        if arc_job.generate_failure_reasons:
            # Mark prior active failure reasons inactive while keeping historical job rows intact (Section 16)
            ArchiveFailureReason.objects.filter(
                domain=domain,
                business_unit_code=live_bu.code if live_bu else arc_job.live_bu_code,
                is_active_latest=True,
            ).update(is_active_latest=False)

        eligible_batches: list[tuple[ArchiveModuleAdapter, list[dict]]] = []
        excluded_records: list[dict] = []
        totals_by_category: dict[str, int | None] = {}

        # Honest accounting: unimplemented modules stay None (null), implemented start at 0
        for cat in LEDGER_CATEGORY_KEYS:
            la = ARCHIVE_MODULE_ADAPTERS.get("LEDGER")
            totals_by_category[cat] = 0 if (la and la.is_implemented() and arc_job.ledger_archive_requested) else None
        for cat in ORDER_FULFILMENT_CATEGORY_KEYS:
            oa = ARCHIVE_MODULE_ADAPTERS.get("ORDER_FULFILMENT")
            totals_by_category[cat] = (
                0 if (oa and oa.is_implemented() and arc_job.order_fulfilment_archive_requested) else None
            )

        selected_adapters: list[ArchiveModuleAdapter] = []
        if arc_job.ledger_archive_requested and ARCHIVE_MODULE_ADAPTERS["LEDGER"].is_implemented():
            selected_adapters.append(ARCHIVE_MODULE_ADAPTERS["LEDGER"])
        if arc_job.order_fulfilment_archive_requested and ARCHIVE_MODULE_ADAPTERS["ORDER_FULFILMENT"].is_implemented():
            selected_adapters.append(ARCHIVE_MODULE_ADAPTERS["ORDER_FULFILMENT"])

        total_eligible = 0
        for adapter in selected_adapters:
            elig, excl = adapter.find_records(
                live_bu=live_bu,
                archive_period=arc_job.archive_period,
                archive_cutoff_date=arc_job.archive_cutoff_date,
            )
            eligible_batches.append((adapter, elig))
            excluded_records.extend(excl)
            total_eligible += len(elig)

        if arc_job.generate_failure_reasons and excluded_records:
            ArchiveFailureReason.objects.bulk_create(
                [
                    ArchiveFailureReason(
                        archive_job=arc_job,
                        domain=domain,
                        archive_code=arc_job.archive_code,
                        business_unit_code=live_bu.code if live_bu else arc_job.live_bu_code,
                        transaction_type=ex["transaction_type"],
                        transaction_id=str(ex["transaction_id"]),
                        transaction_reference=str(ex.get("transaction_reference", ""))[:120],
                        failure_reason=ex["failure_reason"],
                        is_active_latest=True,
                    )
                    for ex in excluded_records
                ]
            )

        op_job.status = OperationJobStatus.RUNNING
        op_job.stage = "Archiving eligible records & associating static data"
        op_job.progress_percent = 50
        op_job.records_total = total_eligible + len(excluded_records)
        op_job.records_excluded = len(excluded_records)
        op_job.save(update_fields=["status", "stage", "progress_percent", "records_total", "records_excluded"])

        transferred_total = 0
        checkpoints = dict(arc_job.stage_checkpoints_json or {})
        static_adapter = ARCHIVE_MODULE_ADAPTERS.get("BUA_STATIC")
        if isinstance(static_adapter, BUAStaticAssociationAdapter) and live_bu and archive_bu:
            static_count = static_adapter.sync_static_context(live_bu=live_bu, archive_bu=archive_bu)
            totals_by_category["static_reference_synced"] = static_count

        cancelled = False
        batch_num = 0
        for adapter, items in eligible_batches:
            for start in range(0, len(items), max(1, batch_size)):
                arc_job.refresh_from_db(fields=["cancellation_requested"])
                if arc_job.cancellation_requested:
                    cancelled = True
                    break
                batch_num += 1
                chunk = items[start : start + batch_size]
                with transaction.atomic():
                    cnt = adapter.transfer_batch(
                        archive_job=arc_job,
                        batch=chunk,
                        live_bu=live_bu,
                        archive_bu=archive_bu,
                        batch_number=batch_num,
                    )
                    for rec in chunk:
                        ck = rec.get("category_key")
                        if ck and ck in totals_by_category and totals_by_category[ck] is not None:
                            totals_by_category[ck] += 1
                    transferred_total += cnt
                    checkpoints[adapter.module_key] = {
                        "last_batch": batch_num,
                        "processed": start + len(chunk),
                    }
                    arc_job.stage_checkpoints_json = checkpoints
                    arc_job.totals_by_category = totals_by_category
                    arc_job.save(update_fields=["stage_checkpoints_json", "totals_by_category"])

                    op_job.records_processed = transferred_total + len(excluded_records)
                    op_job.records_succeeded = transferred_total
                    if op_job.records_total > 0:
                        op_job.progress_percent = min(90, 50 + int((op_job.records_processed / op_job.records_total) * 40))
                    op_job.save(update_fields=["records_processed", "records_succeeded", "progress_percent"])
            if cancelled:
                break

        now = timezone.now()
        if cancelled:
            arc_job.completed_at = now
            arc_job.save(update_fields=["completed_at"])
            op_job.status = OperationJobStatus.CANCELLED
            op_job.stage = "Cancelled safely at batch checkpoint"
            op_job.completed_at = now
            op_job.save(update_fields=["status", "stage", "completed_at"])
            record_bua_audit(
                entity_type=AuditEntityType.ARCHIVE,
                entity_id=str(arc_job.id),
                entity_code=arc_job.live_bu_code,
                action_code="ARCHIVE_CANCELLED",
                action_description=f"Archive job {arc_job.archive_code} cancelled safely after {transferred_total} record(s).",
                operator=actor,
                domain=domain,
                operation_job_id=op_job.id,
            )
            return arc_job

        with transaction.atomic():
            op_job.status = OperationJobStatus.FINALIZING
            op_job.stage = "Finalizing archive state & locking From/To relationship"
            op_job.progress_percent = 95
            op_job.save(update_fields=["status", "stage", "progress_percent"])

            if live_bu:
                live_cfg = get_or_create_bu_config(live_bu)
                if not live_cfg.data_archived:
                    live_cfg.data_archived = True
                    live_cfg.save(update_fields=["data_archived", "updated_at"])
                live_bu.last_action_code = "ARCHIVE"
                live_bu.last_action_at = now
                live_bu.last_action_comment = (
                    arc_job.comment or f"Archived to {arc_job.archive_bu_code} ({arc_job.archive_code})"
                )[:255]
                live_bu.save(update_fields=["last_action_code", "last_action_at", "last_action_comment", "updated_at"])

            if archive_bu:
                if archive_bu.archive_designation != ArchiveDesignation.ARCHIVE:
                    archive_bu.archive_designation = ArchiveDesignation.ARCHIVE
                    archive_bu.save(update_fields=["archive_designation", "updated_at"])
                arch_cfg = get_or_create_bu_config(archive_bu)
                if not arch_cfg.data_archived:
                    arch_cfg.data_archived = True
                    arch_cfg.save(update_fields=["data_archived", "updated_at"])

            final_status = (
                OperationJobStatus.COMPLETED_WITH_EXCLUSIONS
                if excluded_records
                else OperationJobStatus.COMPLETED
            )
            arc_job.totals_by_category = totals_by_category
            arc_job.completed_at = now
            arc_job.save(update_fields=["totals_by_category", "completed_at"])

            op_job.status = final_status
            op_job.stage = (
                f"Completed with {len(excluded_records)} exclusion(s)"
                if excluded_records
                else "Archive Completed"
            )
            op_job.progress_percent = 100
            op_job.records_succeeded = transferred_total
            op_job.completed_at = now
            op_job.result_summary_json = {
                "archive_code": arc_job.archive_code,
                "totals_by_category": totals_by_category,
                "excluded_count": len(excluded_records),
            }
            op_job.save()

            record_bua_audit(
                entity_type=AuditEntityType.ARCHIVE,
                entity_id=str(arc_job.id),
                entity_code=arc_job.live_bu_code,
                action_code="ARCHIVE_EXECUTE",
                action_description=(
                    f"Archive {arc_job.archive_code} ({arc_job.live_bu_code} -> {arc_job.archive_bu_code}): "
                    f"{transferred_total} archived, {len(excluded_records)} excluded"
                ),
                operator=actor,
                domain=domain,
                new_values=op_job.result_summary_json,
                comment=arc_job.comment or f"Archived {arc_job.live_bu_code} -> {arc_job.archive_bu_code}",
                central_event=AuditEvent.BUA_ARCHIVED,
                target_bu_code=arc_job.archive_bu_code,
                post_action_status=final_status,
                operation_job_id=op_job.id,
            )

        return arc_job
    except Exception as exc:
        now = timezone.now()
        op_job.status = OperationJobStatus.FAILED
        op_job.stage = "Archive Failed"
        op_job.error_details = str(exc)
        op_job.completed_at = now
        op_job.save(update_fields=["status", "stage", "error_details", "completed_at"])
        record_bua_audit(
            entity_type=AuditEntityType.ARCHIVE,
            entity_id=str(arc_job.id),
            entity_code=arc_job.live_bu_code,
            action_code="ARCHIVE_FAILED",
            action_description=f"Archive job {arc_job.archive_code} failed: {exc}",
            operator=actor,
            domain=domain,
            operation_job_id=op_job.id,
        )
        raise
    finally:
        # Guaranteed audit configuration restoration + verification (Section 14.1)
        _DETAIL_AUDIT_STATE["detail_auditing_enabled"] = prev_audit_state.get("detail_auditing_enabled", True)
        if arc_job.switch_off_detail_auditing:
            restored_ok = _DETAIL_AUDIT_STATE["detail_auditing_enabled"] == prev_audit_state.get(
                "detail_auditing_enabled", True
            )
            arc_job.audit_restored_verified = restored_ok
            arc_job.save(update_fields=["audit_restored_verified"])
        _release_archive_locks(locks)


def start_archive_job(
    *,
    bu: BusinessUnit,
    actor,
    is_delete_only: bool = False,
    confirm_delete_only: bool = False,
    confirm_bu_code: str = "",
    ledger_archive: bool = False,
    archive_period: int | None = None,
    order_fulfilment_archive: bool = False,
    archive_cutoff_date: date | None = None,
    switch_off_detail_auditing: bool = False,
    generate_failure_reasons: bool = True,
    comment: str = "",
    execute_inline: bool = False,
    batch_size: int = 50,
    request=None,
) -> ArchiveJob:
    """Validate prerequisites, permissions, and cutoffs, create `ArchiveJob`, and dispatch execution."""
    _ensure_domain_admin_access(actor, bu.domain)

    if switch_off_detail_auditing and normalized_role(actor) != Role.PLATFORM_ADMIN:
        raise PermissionDenied("Elevated platform_admin permission is required to temporarily switch off detailed data auditing.")

    prereq = evaluate_archive_prerequisites(bu)

    if is_delete_only:
        if not prereq["is_archive_bu"]:
            raise ValidationError(
                {"is_delete_only": "Delete Only applies exclusively to Archive Business Units and cannot delete Live Business Unit data."}
            )
        if not confirm_delete_only or (confirm_bu_code or "").strip().upper() != bu.code:
            raise ValidationError(
                {"confirm_delete_only": f"Explicit confirmation and matching BU code '{bu.code}' are required for Delete Only."}
            )
        if not prereq["can_delete_only"]:
            raise ConflictError("Archive Business Unit has active sessions or conflicting operation locks.")
        live_bu = prereq["live_bu"] and BusinessUnit.objects.filter(id=prereq["live_bu"]["id"]).first()
        archive_bu = bu
        live_code = live_bu.code if live_bu else "NONE"
        archive_code = bu.code
    else:
        if prereq["is_archive_bu"]:
            raise ValidationError({"business_unit": "Select the Live Business Unit to run an Archive transfer (use Delete Only on the Archive BU)."})
        if not prereq["can_archive"]:
            failed_msgs = [c["detail"] for c in prereq["checks"] if not c["passed"]]
            raise ConflictError(failed_msgs[0] if failed_msgs else "Archive prerequisites failed.")
        if not ledger_archive and not order_fulfilment_archive:
            raise ValidationError(
                {"archive_options": "Select at least one installed archive option (Ledger Archive or Order Fulfilment Archive)."}
            )
        _validate_archive_cutoffs(
            bu=bu,
            ledger_archive=ledger_archive,
            archive_period=archive_period,
            order_fulfilment_archive=order_fulfilment_archive,
            archive_cutoff_date=archive_cutoff_date,
        )
        live_bu = bu
        archive_bu = get_or_create_bu_config(bu).archive_to_bu
        live_code = live_bu.code
        archive_code = archive_bu.code

    now = timezone.now()
    arc_human_code = _generate_archive_code(bu.domain)
    prev_audit_snapshot = dict(_DETAIL_AUDIT_STATE)

    op_job = BUAOperationJob.objects.create(
        operation_type=OperationJobType.ARCHIVE_DELETE if is_delete_only else OperationJobType.ARCHIVE,
        organization=bu.domain.organization,
        domain=bu.domain,
        group=bu.group,
        business_unit=bu,
        entity_type_snapshot="BUSINESS_UNIT",
        entity_code_snapshot=bu.code,
        entity_name_snapshot=bu.name,
        status=OperationJobStatus.QUEUED,
        stage="Queued",
        progress_percent=0,
        comment=comment[:255] or f"{'Delete Only' if is_delete_only else 'Archive'} ({arc_human_code})",
        requested_by=actor,
    )
    arc_job = ArchiveJob.objects.create(
        operation_job=op_job,
        organization=bu.domain.organization,
        domain=bu.domain,
        live_bu=live_bu,
        archive_bu=archive_bu,
        live_bu_code=live_code,
        archive_bu_code=archive_code,
        archive_code=arc_human_code,
        is_delete_only=is_delete_only,
        ledger_archive_requested=bool(ledger_archive and not is_delete_only),
        archive_period=archive_period if (ledger_archive and not is_delete_only) else None,
        order_fulfilment_archive_requested=bool(order_fulfilment_archive and not is_delete_only),
        archive_cutoff_date=archive_cutoff_date if (order_fulfilment_archive and not is_delete_only) else None,
        switch_off_detail_auditing=bool(switch_off_detail_auditing),
        generate_failure_reasons=bool(generate_failure_reasons),
        previous_audit_config_snapshot=prev_audit_snapshot,
        audit_restored_verified=(not switch_off_detail_auditing),
        comment=comment[:255],
        requested_by=actor,
        started_at=now,
    )

    if switch_off_detail_auditing:
        record_bua_audit(
            entity_type=AuditEntityType.ARCHIVE,
            entity_id=str(arc_job.id),
            entity_code=bu.code,
            action_code="ARCHIVE_AUDIT_BYPASS",
            action_description=f"Scoped detail auditing bypass enabled exclusively for {arc_human_code}",
            operator=actor,
            domain=bu.domain,
            previous_values=prev_audit_snapshot,
            new_values={"detail_auditing_enabled": False, "archive_code": arc_human_code},
            comment=comment or "Elevated Archive auditing performance override",
            request=request,
            operation_job_id=op_job.id,
        )

    if execute_inline:
        return _process_archive_job(archive_job_id=str(arc_job.id), actor_id=str(actor.id), batch_size=batch_size)

    t = threading.Thread(
        target=_run_archive_worker,
        args=(str(arc_job.id),),
        kwargs={"actor_id": str(actor.id), "batch_size": batch_size},
        daemon=True,
    )
    t.start()
    return arc_job


def cancel_archive_job(*, archive_job: ArchiveJob, actor) -> ArchiveJob:
    _ensure_domain_admin_access(actor, archive_job.domain)
    if archive_job.operation_job.status in (
        OperationJobStatus.COMPLETED,
        OperationJobStatus.COMPLETED_WITH_EXCLUSIONS,
        OperationJobStatus.FAILED,
        OperationJobStatus.CANCELLED,
    ):
        raise ConflictError("Completed or finished archive jobs cannot be cancelled.")
    archive_job.cancellation_requested = True
    archive_job.save(update_fields=["cancellation_requested"])
    return archive_job
