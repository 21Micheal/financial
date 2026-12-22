"""
bua/services_delete.py

Phase 6 Extension (Stage 6) — Controlled Business Unit Deletion:
  - Extensible `DeletionDependencyAdapter` registry checking internal BUA records and future ERP
    module dependencies (GL journals, Report Models, Filters, Form Files, Business Rules)
  - Strict pre-deletion assessment blocking deletion of units with financial/operational transactions,
    active undeleted archived records, Online/Going Offline status, active operator sessions,
    active exclusive locks, or Live unsynchronized state
  - Mandatory backup verification reference & two-step confirmation requirement
  - Atomic deletion with exclusive DELETE lock, adapter cleanup execution, and permanent durable
    `BUAAuditLog` + `BUAOperationJob` + `AuditLog` retention surviving BU deletion
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from audit.models import AuditEvent

from .models import (
    AccountReference,
    ArchiveDesignation,
    ArchiveJob,
    ArchivedRecordTrace,
    AuditEntityType,
    BUAAuditLog,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitConfig,
    BusinessUnitNameConfig,
    BusinessUnitOperationLock,
    BusinessUnitUserAccess,
    ConnectionStatus,
    OperationJobStatus,
    OperationJobType,
    OperationLockType,
    OperatorPreference,
    OperatorSession,
    PackManifest,
    SyncJob,
)
from .services import (
    ConflictError,
    _ensure_domain_admin_access,
    get_or_create_bu_config,
    get_session_idle_timeout_seconds,
    record_bua_audit,
)
from .services_access import sweep_expired_operation_locks


# ── Extensible Deletion Dependency Adapter Registry ──────────────────────────


class DeletionDependencyAdapter(ABC):
    """Contract for ERP modules to inspect dependencies and clean up non-transactional artifacts before BU deletion."""

    module_key: str = ""
    module_label: str = ""

    def is_implemented(self) -> bool:
        return False

    @abstractmethod
    def assess(self, bu: BusinessUnit) -> dict:
        """
        Return:
          {
            "module_key": str,
            "module_label": str,
            "implemented": bool,
            "blocking": bool,
            "count": int | None,
            "detail": str,
          }
        """

    def cleanup_for_unit(self, bu: BusinessUnit, *, actor) -> dict:
        """Remove or detach module-owned configuration artifacts inside the deletion transaction."""
        return {"module_key": self.module_key, "cleaned": 0}


class _PendingFutureModuleDeletionAdapter(DeletionDependencyAdapter):
    def __init__(self, module_key: str, module_label: str, note: str):
        self.module_key = module_key
        self.module_label = module_label
        self.note = note

    def is_implemented(self) -> bool:
        return False

    def assess(self, bu: BusinessUnit) -> dict:
        return {
            "module_key": self.module_key,
            "module_label": self.module_label,
            "implemented": False,
            "blocking": False,
            "count": None,
            "detail": self.note,
        }


DELETION_DEPENDENCY_ADAPTERS: dict[str, DeletionDependencyAdapter] = {}


def register_deletion_adapter(adapter: DeletionDependencyAdapter) -> None:
    DELETION_DEPENDENCY_ADAPTERS[adapter.module_key] = adapter


def reset_default_deletion_adapters() -> None:
    DELETION_DEPENDENCY_ADAPTERS.clear()
    defaults = [
        _PendingFutureModuleDeletionAdapter(
            "GL_TRANSACTIONS",
            "Financial & Budget Transactions (GL / Ledger)",
            "Pending Phase 7 Multi-Ledger implementation; guarded meanwhile via `has_posted_transactions`.",
        ),
        _PendingFutureModuleDeletionAdapter(
            "REPORT_MODELS",
            "Report Models",
            "Pending Phase 7/8 Reporting module; no standalone Report Model tables installed yet.",
        ),
        _PendingFutureModuleDeletionAdapter(
            "FILTERS",
            "Filters & Data Dictionary",
            "Pending Filter Data Dictionary module; no Filter artifacts installed yet.",
        ),
        _PendingFutureModuleDeletionAdapter(
            "FORM_FILES",
            "Form Files & Document Layouts",
            "Pending Forms & Document Format storage module.",
        ),
        _PendingFutureModuleDeletionAdapter(
            "BUSINESS_RULES",
            "Business Rules",
            "Pending Event / Business Rules engine.",
        ),
    ]
    for ad in defaults:
        DELETION_DEPENDENCY_ADAPTERS[ad.module_key] = ad


reset_default_deletion_adapters()


# ── Assessment & Controlled Deletion ─────────────────────────────────────────


def assess_business_unit_deletion(*, bu: BusinessUnit, actor) -> dict:
    """
    Analyze all operational, financial, archive, static, and future-module dependencies
    before permitting controlled Business Unit deletion.
    """
    _ensure_domain_admin_access(actor, bu.domain)
    sweep_expired_operation_locks(domain=bu.domain)
    cfg = get_or_create_bu_config(bu)

    blockers: list[dict] = []
    warnings: list[dict] = []

    def add_blocker(key: str, label: str, detail: str):
        blockers.append({"key": key, "label": label, "detail": detail})

    def add_warning(key: str, label: str, detail: str):
        warnings.append({"key": key, "label": label, "detail": detail})

    # 1. Operational Status & Active Sessions
    if bu.connection_status != ConnectionStatus.OFFLINE:
        add_blocker(
            "status_not_offline",
            "Business Unit Must Be Offline",
            f"Current status is {bu.get_connection_status_display()}. Take the Business Unit Offline before deleting.",
        )

    cutoff = timezone.now() - timedelta(seconds=get_session_idle_timeout_seconds())
    active_sessions = OperatorSession.objects.filter(
        business_unit=bu,
        is_active=True,
        last_heartbeat_at__gte=cutoff,
    ).count()
    if active_sessions > 0:
        add_blocker(
            "active_sessions",
            "Active Operator Sessions",
            f"{active_sessions} active operator session(s) are connected to '{bu.code}'.",
        )

    # 2. Active Exclusive Locks & Running Jobs
    active_locks = list(
        BusinessUnitOperationLock.objects.filter(business_unit=bu, is_active=True).values_list(
            "operation_type", flat=True
        )
    )
    if active_locks:
        add_blocker(
            "active_locks",
            "Active Operation Lock",
            f"Exclusive operation lock(s) active: {', '.join(active_locks)}.",
        )
    running_jobs = BUAOperationJob.objects.filter(
        business_unit=bu,
        status__in=[
            OperationJobStatus.QUEUED,
            OperationJobStatus.PREPARING,
            OperationJobStatus.VALIDATING,
            OperationJobStatus.RUNNING,
            OperationJobStatus.FINALIZING,
        ],
    ).count()
    if running_jobs > 0:
        add_blocker(
            "running_jobs",
            "Running Background Jobs",
            f"{running_jobs} active background job(s) target '{bu.code}'.",
        )

    # 3. Synchronization check (strict for Live units; Store/Draft warns)
    if bu.sync_required:
        if bu.is_live_environment:
            add_blocker(
                "sync_required",
                "Domain Synchronization Required",
                "Live Business Unit requires Domain synchronization before deletion.",
            )
        else:
            add_warning(
                "sync_required",
                "Unsynchronized Store Copy",
                "Store / Packed Store unit is marked Sync Needed; deleting removes this unpromoted copy.",
            )

    # 4. Financial / Operational Transactions Guard
    if bu.has_posted_transactions:
        add_blocker(
            "posted_transactions",
            "Financial / Operational Transactions Exist",
            (
                f"Business unit '{bu.code}' contains posted financial or operational transactions. "
                "Casual deletion is prohibited; use Archiving or controlled lifecycle management."
            ),
        )

    # 5. Archived Transactions & Archive Pairing
    active_archived_traces = ArchivedRecordTrace.objects.filter(
        domain=bu.domain,
        deleted_at__isnull=True,
    ).filter(Q(source_bu=bu) | Q(archive_bu=bu)).count()
    if active_archived_traces > 0:
        add_blocker(
            "archived_transactions",
            "Active Archived Transactions Exist",
            (
                f"{active_archived_traces} active archived record trace(s) reference '{bu.code}'. "
                "Run Archive Delete Only on the Archive BU before deletion."
            ),
        )

    archive_source = getattr(bu, "archive_source_config", None)
    if cfg.data_archived or (archive_source and archive_source.data_archived):
        add_blocker(
            "archive_history_locked",
            "Completed Archive Relationship Locked",
            "Archiving has already been executed on this Business Unit pairing; deletion is restricted to preserve archive audit integrity.",
        )
    elif cfg.archive_to_bu_id:
        add_warning(
            "archive_link_present",
            "Archive Pairing Configured",
            f"1-to-1 Archive destination '{cfg.archive_to_bu.code}' will be unlinked on deletion (no data archived yet).",
        )
    elif archive_source:
        add_warning(
            "archive_source_present",
            "Paired as Archive Target",
            f"Live unit '{archive_source.business_unit.code}' currently targets '{bu.code}' for archiving; pairing will be cleared.",
        )

    # 6. Registered Module Dependencies (Future ERP Modules + Custom Adapters)
    module_assessments: list[dict] = []
    for adapter in DELETION_DEPENDENCY_ADAPTERS.values():
        res = adapter.assess(bu)
        module_assessments.append(res)
        if res.get("blocking"):
            add_blocker(f"module_{res['module_key'].lower()}", res["module_label"], res["detail"])

    # 7. Internal Static & Related Objects Inventory
    user_grants_cnt = BusinessUnitUserAccess.objects.filter(business_unit=bu).count()
    user_defaults_cnt = OperatorPreference.objects.filter(default_business_unit=bu).count()
    acct_cnt = AccountReference.objects.filter(domain=bu.domain, business_unit=bu).count()
    addr_links_cnt = BusinessUnitAddressLink.objects.filter(business_unit=bu).count()
    child_copies_cnt = BusinessUnit.objects.filter(copied_from=bu).count()
    hist_archive_cnt = ArchiveJob.objects.filter(Q(live_bu=bu) | Q(archive_bu=bu)).count()
    hist_sync_cnt = SyncJob.objects.filter(source_bu=bu).count()
    hist_pack_cnt = PackManifest.objects.filter(source_bu=bu).count()
    hist_audit_cnt = BUAAuditLog.objects.filter(domain=bu.domain, entity_code=bu.code).count()

    if user_defaults_cnt > 0:
        add_warning(
            "user_defaults",
            "User Default Business Unit References",
            f"{user_defaults_cnt} user(s) have '{bu.code}' set as their default Business Unit; fallback selection will activate after deletion.",
        )
    if child_copies_cnt > 0:
        add_warning(
            "child_copies",
            "Copied Child Units Reference This Source",
            f"{child_copies_cnt} copied unit(s) reference '{bu.code}' via copied_from; lineage metadata stays preserved.",
        )

    return {
        "business_unit": {
            "id": str(bu.id),
            "code": bu.code,
            "name": bu.name,
            "group_code": bu.group.code,
            "group_name": bu.group.name,
            "group_type": bu.group.group_type,
            "group_type_display": bu.group.get_group_type_display(),
            "connection_status": bu.connection_status,
            "setup_status": bu.setup_status,
            "archive_designation": bu.archive_designation,
            "has_posted_transactions": bu.has_posted_transactions,
            "sync_required": bu.sync_required,
        },
        "can_delete": len(blockers) == 0,
        "blockers": blockers,
        "warnings": warnings,
        "module_dependencies": module_assessments,
        "internal_dependencies": {
            "user_access_grants": user_grants_cnt,
            "user_defaults": user_defaults_cnt,
            "bu_account_references": acct_cnt,
            "address_links": addr_links_cnt,
            "child_copies": child_copies_cnt,
            "has_bun_config": BusinessUnitNameConfig.objects.filter(business_unit=bu).exists(),
        },
        "preserved_history": {
            "archive_jobs": hist_archive_cnt,
            "sync_jobs": hist_sync_cnt,
            "pack_manifests": hist_pack_cnt,
            "bua_audit_logs": hist_audit_cnt,
        },
    }


def delete_business_unit_controlled(
    *,
    bu: BusinessUnit,
    confirm_code: str,
    confirm_acknowledge: bool,
    backup_confirmed: bool,
    backup_reference: str,
    comment: str = "",
    actor,
    request=None,
) -> dict:
    """
    Execute controlled Business Unit deletion after pre-deletion assessment, exclusive DELETE locking,
    mandatory backup verification, explicit two-step confirmation, adapter cleanup, and durable audit preservation.
    """
    _ensure_domain_admin_access(actor, bu.domain)

    cleaned_confirm = (confirm_code or "").strip().upper()
    cleaned_backup_ref = (backup_reference or "").strip()
    if not backup_confirmed or not cleaned_backup_ref:
        raise ValidationError(
            {"backup_reference": "Confirmed backup verification and a valid Backup Reference are mandatory before deletion."}
        )
    if not confirm_acknowledge or cleaned_confirm != bu.code:
        raise ValidationError(
            {"confirm_code": f"Explicit confirmation and exact BU code '{bu.code}' are required to delete."}
        )

    sweep_expired_operation_locks(domain=bu.domain)

    with transaction.atomic():
        locked_bu = (
            BusinessUnit.objects.select_for_update(of=("self",))
            .select_related("domain", "domain__organization", "group")
            .get(pk=bu.pk)
        )

        assessment = assess_business_unit_deletion(bu=locked_bu, actor=actor)
        if not assessment["can_delete"]:
            first = assessment["blockers"][0]
            raise ConflictError(f"{first['label']}: {first['detail']}")

        now = timezone.now()
        try:
            lock = BusinessUnitOperationLock.objects.create(
                domain=locked_bu.domain,
                business_unit=locked_bu,
                operation_type=OperationLockType.DELETE,
                locked_by=actor,
                expires_at=now + timedelta(minutes=10),
                notes=f"Controlled BU deletion ({cleaned_backup_ref})"[:255],
                is_active=True,
            )
        except IntegrityError:
            raise ConflictError(f"Business unit '{locked_bu.code}' already holds an active operation lock.")

        domain = locked_bu.domain
        group = locked_bu.group
        bu_id_str = str(locked_bu.id)
        bu_code = locked_bu.code
        bu_name = locked_bu.name
        grp_code = group.code
        grp_type_display = group.get_group_type_display()

        adapter_cleanups = []
        for adapter in DELETION_DEPENDENCY_ADAPTERS.values():
            adapter_cleanups.append(adapter.cleanup_for_unit(locked_bu, actor=actor))

        # Detach operator defaults & remove non-transactional Phase 7 ledger definitions before BU deletion
        OperatorPreference.objects.filter(default_business_unit=locked_bu).update(default_business_unit=None)
        from ledger.models import BudgetLabel, BusinessUnitReportModel, FilterDictionaryState, LedgerBook, LedgerJournal, LedgerSetup, LedgerTransaction

        if LedgerTransaction.objects.filter(business_unit=locked_bu).exists() or LedgerJournal.objects.filter(business_unit=locked_bu).exists():
            raise ConflictError(f"Business unit '{locked_bu.code}' has LedgerJournal / LedgerTransaction rows and cannot be deleted.")

        cfg = get_or_create_bu_config(locked_bu)
        if cfg.primary_budget_ledger_book_id or cfg.purchase_commitment_ledger_book_id or cfg.expected_revenue_ledger_book_id:
            cfg.primary_budget_ledger_book = None
            cfg.purchase_commitment_ledger_book = None
            cfg.expected_revenue_ledger_book = None
            cfg.save(update_fields=["primary_budget_ledger_book", "purchase_commitment_ledger_book", "expected_revenue_ledger_book"])

        BusinessUnitReportModel.objects.filter(business_unit=locked_bu).delete()
        FilterDictionaryState.objects.filter(business_unit=locked_bu).delete()
        BudgetLabel.objects.filter(business_unit=locked_bu).delete()
        LedgerSetup.objects.filter(business_unit=locked_bu).delete()
        LedgerBook.objects.filter(business_unit=locked_bu).delete()

        # Create durable Operation Job BEFORE row deletion (FK sets business_unit=NULL automatically via SET_NULL)
        action_comment = (
            comment.strip() or f"Deleted BU {bu_code} (Backup Ref: {cleaned_backup_ref})"
        )[:255]
        op_job = BUAOperationJob.objects.create(
            operation_type=OperationJobType.DELETE_BU,
            organization=domain.organization,
            domain=domain,
            group=group,
            business_unit=None,
            entity_type_snapshot="BUSINESS_UNIT",
            entity_code_snapshot=bu_code,
            entity_name_snapshot=bu_name,
            status=OperationJobStatus.COMPLETED,
            stage="Business Unit Deleted (History Retained)",
            progress_percent=100,
            records_total=1,
            records_processed=1,
            records_succeeded=1,
            result_summary_json={
                "deleted_bu_id": bu_id_str,
                "deleted_bu_code": bu_code,
                "deleted_bu_name": bu_name,
                "group_code": grp_code,
                "backup_reference": cleaned_backup_ref,
                "internal_dependencies": assessment["internal_dependencies"],
                "preserved_history": assessment["preserved_history"],
                "adapter_cleanups": adapter_cleanups,
            },
            comment=action_comment,
            requested_by=actor,
            started_at=now,
            completed_at=now,
        )

        # Write permanent BUAAuditLog & central AuditLog surviving BU deletion
        record_bua_audit(
            entity_type=AuditEntityType.BUSINESS_UNIT,
            entity_id=bu_id_str,
            entity_code=bu_code,
            action_code="DELETE_BU",
            action_description=(
                f"Deleted Business Unit '{bu_code}' ({bu_name}) from {grp_type_display} group '{grp_code}' "
                f"(Backup Ref: {cleaned_backup_ref})"
            ),
            operator=actor,
            domain=domain,
            previous_values={
                "code": bu_code,
                "name": bu_name,
                "group_code": grp_code,
                "group_type": group.group_type,
                "setup_status": locked_bu.setup_status,
                "archive_designation": locked_bu.archive_designation,
            },
            new_values={
                "deleted": True,
                "backup_reference": cleaned_backup_ref,
                "adapter_cleanups": adapter_cleanups,
            },
            comment=action_comment,
            request=request,
            central_event=AuditEvent.BUA_UNIT_DELETED,
            group_code_snapshot=grp_code,
            source_environment=f"{grp_type_display} / {grp_code}",
            post_action_status="DELETED",
            operation_job_id=op_job.id,
        )

        # Release lock explicitly & delete BU row (protected against posted transactions in BusinessUnit.delete())
        lock.is_active = False
        lock.released_at = now
        lock.save(update_fields=["is_active", "released_at"])
        locked_bu.delete()

        return {
            "deleted": True,
            "deleted_bu_id": bu_id_str,
            "deleted_bu_code": bu_code,
            "deleted_bu_name": bu_name,
            "group_code": grp_code,
            "backup_reference": cleaned_backup_ref,
            "job_id": str(op_job.id),
        }
