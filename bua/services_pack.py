"""
bua/services_pack.py

Phase 6 Extension (Stage 5) — Business Unit Packing & Store-to-Live Conversion:
  - Controlled Packing of a single Live Business Unit or multiple Business Units from ONE Live Group
    into an empty or non-conflicting Store or Packed Store Group within the same organization's Domain
  - Strict Store/Packed Store destination validation, 100-unit capacity enforcement, non-overwriting collision check
  - `Suppress Transactions` option & `Reporting Backup Set` snapshot capture
  - Full `Domain.build_snapshot()` capture for `PACKED_STORE` targets & `PackManifest` generation
  - Dedicated `Store` / `Packed Store` -> `Live` Group Conversion with prechecks, synchronization & non-Archive gates,
    Live BU uniqueness verification, Offline post-conversion safety, and durable audit trails
"""
from __future__ import annotations

import threading
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, close_old_connections, transaction
from django.utils import timezone

from audit.models import AuditEvent

from .models import (
    AccountReference,
    ArchiveDesignation,
    AuditEntityType,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitConfig,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    BusinessUnitOperationLock,
    ConnectionStatus,
    ConnectivityStatus,
    Domain,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
    OperationJobStatus,
    OperationJobType,
    OperationLockType,
    OperatorSession,
    PackManifest,
    SetupStatus,
)
from .services import (
    ConflictError,
    _ensure_domain_admin_access,
    get_or_create_bu_config,
    get_session_idle_timeout_seconds,
    record_bua_audit,
)
from .services_access import sweep_expired_operation_locks


def _generate_pack_code(domain: Domain) -> str:
    today_tag = timezone.localdate().strftime("%Y%m%d")
    prefix = f"PACK-{today_tag}-"
    seq = PackManifest.objects.filter(domain=domain, pack_code__startswith=prefix).count() + 1
    while PackManifest.objects.filter(domain=domain, pack_code=f"{prefix}{seq:03d}").exists():
        seq += 1
    return f"{prefix}{seq:03d}"


def _acquire_pack_locks(
    *,
    domain: Domain,
    units: list[BusinessUnit],
    target_group: BusinessUnitGroup,
    actor,
    comment: str,
) -> list[BusinessUnitOperationLock]:
    sweep_expired_operation_locks(domain=domain)
    now = timezone.now()
    expires = now + timedelta(minutes=20)
    locks: list[BusinessUnitOperationLock] = []

    def _release():
        if locks:
            BusinessUnitOperationLock.objects.filter(id__in=[lk.id for lk in locks], is_active=True).update(
                is_active=False, released_at=timezone.now()
            )

    if BusinessUnitOperationLock.objects.filter(group=target_group, is_active=True).exists():
        raise ConflictError(f"Target group '{target_group.code}' is locked by an active operation.")
    try:
        locks.append(
            BusinessUnitOperationLock.objects.create(
                domain=domain,
                group=target_group,
                operation_type=OperationLockType.PACK,
                locked_by=actor,
                expires_at=expires,
                notes=comment[:255] or f"Pack target {target_group.code}",
                is_active=True,
            )
        )
    except IntegrityError:
        raise ConflictError(f"Target group '{target_group.code}' already holds an active operation lock.")

    for u in units:
        active = BusinessUnitOperationLock.objects.filter(business_unit=u, is_active=True).first()
        if active is not None:
            _release()
            raise ConflictError(
                f"Source business unit '{u.code}' has an active {active.operation_type} lock."
            )
        try:
            locks.append(
                BusinessUnitOperationLock.objects.create(
                    domain=domain,
                    business_unit=u,
                    operation_type=OperationLockType.PACK,
                    locked_by=actor,
                    expires_at=expires,
                    notes=comment[:255] or f"Packing {u.code}",
                    is_active=True,
                )
            )
        except IntegrityError:
            _release()
            raise ConflictError(f"Source business unit '{u.code}' already holds an active lock.")
    return locks


def _release_locks(locks: list[BusinessUnitOperationLock]) -> None:
    if not locks:
        return
    BusinessUnitOperationLock.objects.filter(id__in=[lk.id for lk in locks], is_active=True).update(
        is_active=False, released_at=timezone.now()
    )


def validate_pack_request(
    *,
    source_group_id: str | None = None,
    source_bu_ids: list[str] | None = None,
    target_group_id: str,
    suppress_transactions: bool = False,
    reporting_backup_set: bool = False,
    actor,
) -> dict:
    """
    Validate Pack eligibility, single-source-group rule, destination Store/Packed Store rules,
    100-unit capacity, and non-overwriting collision checks.
    """
    target_group = BusinessUnitGroup.objects.select_related("domain", "domain__organization").filter(
        id=target_group_id
    ).first()
    if target_group is None:
        raise ValidationError({"target_group_id": "Destination Store / Packed Store group not found."})
    _ensure_domain_admin_access(actor, target_group.domain)
    domain = target_group.domain

    if target_group.group_type not in (GroupType.STORE, GroupType.PACKED_STORE):
        raise ValidationError(
            {"target_group_id": "Destination group must be of type Store or Packed Store (cannot pack into Live)."}
        )

    cleaned_ids = [str(bid) for bid in (source_bu_ids or []) if bid]
    if source_group_id:
        src_group = BusinessUnitGroup.objects.select_related("domain").filter(id=source_group_id).first()
        if src_group is None:
            raise ValidationError({"source_group_id": "Source Business Unit Group not found."})
        if src_group.domain_id != domain.id:
            raise PermissionDenied("Cross-organization packing is strictly prohibited.")
        if cleaned_ids:
            units = list(
                BusinessUnit.objects.filter(domain=domain, id__in=cleaned_ids)
                .select_related("group", "config")
                .order_by("code")
            )
            if len(units) != len(set(cleaned_ids)):
                raise ValidationError({"source_bu_ids": "One or more selected Business Units were not found in this Domain."})
        else:
            units = list(
                BusinessUnit.objects.filter(domain=domain, group=src_group)
                .select_related("group", "config")
                .order_by("code")
            )
    else:
        if not cleaned_ids:
            raise ValidationError({"source_bu_ids": "Select at least one Live Business Unit or source Group to pack."})
        units = list(
            BusinessUnit.objects.filter(domain=domain, id__in=cleaned_ids)
            .select_related("group", "config")
            .order_by("code")
        )
        if len(units) != len(set(cleaned_ids)):
            raise ValidationError({"source_bu_ids": "One or more selected Business Units were not found or belong to another Domain."})
        group_ids = {u.group_id for u in units}
        if len(group_ids) > 1:
            raise ValidationError(
                {"source_bu_ids": "Multi-BU Pack must come from a single source Business Unit Group (SunSystems single-group rule)."}
            )
        src_group = units[0].group if units else None

    if not units:
        raise ValidationError({"source_bu_ids": "No eligible Business Units found in the selected source group."})

    group_ids = {u.group_id for u in units}
    if len(group_ids) > 1 or (src_group and any(u.group_id != src_group.id for u in units)):
        raise ValidationError(
            {"source_bu_ids": "All packed Business Units must belong to the same source Business Unit Group."}
        )

    if src_group.group_type != GroupType.LIVE:
        raise ValidationError(
            {"source_group_id": "Only Live Business Unit Groups / Live Business Units can be packed into a Store or Packed Store."}
        )

    issues: list[str] = []
    warnings: list[str] = []
    cutoff = timezone.now() - timedelta(seconds=get_session_idle_timeout_seconds())
    sweep_expired_operation_locks(domain=domain)

    for u in units:
        if u.archive_designation == ArchiveDesignation.ARCHIVE:
            issues.append(f"Business unit '{u.code}' is an Archive BU and cannot be packed via Live Pack.")
        if u.sync_required:
            issues.append(f"Business unit '{u.code}' requires Domain Synchronization before packing.")
        if OperatorSession.objects.filter(business_unit=u, is_active=True, last_heartbeat_at__gte=cutoff).exists():
            issues.append(f"Business unit '{u.code}' has active operator sessions. Disconnect operators before packing.")
        if BusinessUnitOperationLock.objects.filter(business_unit=u, is_active=True).exists():
            issues.append(f"Business unit '{u.code}' holds an active exclusive operation lock.")

    existing_target_count = BusinessUnit.objects.filter(group=target_group).count()
    if existing_target_count + len(units) > MAX_BUSINESS_UNITS_PER_GROUP:
        issues.append(
            f"Destination group '{target_group.code}' capacity exceeded ({existing_target_count} + {len(units)} > {MAX_BUSINESS_UNITS_PER_GROUP})."
        )

    existing_target_codes = set(BusinessUnit.objects.filter(group=target_group).values_list("code", flat=True))
    collisions = [u.code for u in units if u.code in existing_target_codes]
    if collisions:
        issues.append(
            f"Destination group '{target_group.code}' already contains BU code(s): {', '.join(collisions)}. Existing records cannot be overwritten."
        )

    if target_group.group_type == GroupType.PACKED_STORE:
        warnings.append(
            "Packed Store destination will capture a self-contained Domain reference-data snapshot alongside the packed units."
        )
    if suppress_transactions:
        warnings.append("Suppress Transactions enabled: operational/posted transaction history flags will be excluded.")
    if reporting_backup_set:
        warnings.append("Reporting Backup Set metadata snapshot will be recorded in the Pack Manifest.")

    return {
        "valid": len(issues) == 0,
        "issues": issues,
        "warnings": warnings,
        "domain": domain,
        "source_group": src_group,
        "source_units": units,
        "target_group": target_group,
        "storage_architecture_note": (
            "Logical PostgreSQL tenant/group storage isolation (SQL Server filegroups omitted; "
            "records isolated via Domain + Store/Packed Store group ownership and manifest lineage)."
        ),
    }


def _copy_single_unit_into_store(
    *,
    src_bu: BusinessUnit,
    target_group: BusinessUnitGroup,
    domain: Domain,
    suppress_transactions: bool,
    reporting_backup_set: bool,
    pack_code: str,
    domain_snapshot: dict,
    actor,
) -> tuple[BusinessUnit, int, int]:
    """Copy a single Live BU cleanly into target Store / Packed Store without touching or overwriting Live."""
    now = timezone.now()
    tx_copied = bool(not suppress_transactions and src_bu.has_posted_transactions)

    new_bu = BusinessUnit.objects.create(
        domain=domain,
        group=target_group,
        code=src_bu.code,
        name=src_bu.name,
        description=src_bu.description,
        is_live_environment=False,
        archive_designation=ArchiveDesignation.LIVE,
        connection_status=ConnectionStatus.OFFLINE,
        setup_status=src_bu.setup_status if src_bu.setup_status != SetupStatus.READY else SetupStatus.INCOMPLETE,
        sync_required=True,
        sync_reason=f"Packed ({pack_code}) into {target_group.get_group_type_display()}; synchronize before Live promotion.",
        has_posted_transactions=tx_copied,
        ssc_active=src_bu.ssc_active,
        ssc_connectivity_status=(
            ConnectivityStatus.CONFIGURED_DISCONNECTED if src_bu.ssc_active else ConnectivityStatus.NOT_CONFIGURED
        ),
        data_access_group=src_bu.data_access_group,
        language_code=src_bu.language_code,
        language_description=src_bu.language_description,
        copied_from=src_bu,
        copy_metadata={
            "pack_code": pack_code,
            "source_bu_id": str(src_bu.id),
            "source_code": src_bu.code,
            "source_group_id": str(src_bu.group_id),
            "source_group_code": src_bu.group.code,
            "target_group_id": str(target_group.id),
            "target_group_type": target_group.group_type,
            "suppress_transactions": bool(suppress_transactions),
            "reporting_backup_set": bool(reporting_backup_set),
            "transaction_data_copied": tx_copied,
            "source_snapshot": domain_snapshot if target_group.group_type == GroupType.PACKED_STORE else {},
            "packed_at": now.isoformat(),
            "packed_by": getattr(actor, "email", ""),
        },
        last_action_code="PACK_BU",
        last_action_at=now,
        last_action_comment=f"Packed from {src_bu.group.code}/{src_bu.code} ({pack_code})",
        created_by=actor,
    )

    objects_copied = 1
    objects_skipped = 0

    src_cfg = get_or_create_bu_config(src_bu)
    dest_cfg = get_or_create_bu_config(new_bu)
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
    objects_copied += 1

    for acct in AccountReference.objects.filter(domain=domain, business_unit=src_bu, is_active=True):
        AccountReference.objects.get_or_create(
            domain=domain,
            business_unit=new_bu,
            account_code=acct.account_code,
            defaults={
                "name": acct.name,
                "account_type": acct.account_type,
                "is_memo": acct.is_memo,
                "is_active": acct.is_active,
            },
        )
        objects_copied += 1

    src_bun = BusinessUnitNameConfig.objects.filter(business_unit=src_bu).first()
    if src_bun is not None:
        BusinessUnitNameConfig.objects.update_or_create(
            business_unit=new_bu,
            defaults={
                "domain": domain,
                "lookup_code": "",  # Preserve Domain lookup_code uniqueness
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
        objects_copied += 1

    for lk in BusinessUnitAddressLink.objects.filter(business_unit=src_bu):
        BusinessUnitAddressLink.objects.get_or_create(
            business_unit=new_bu,
            designation=lk.designation,
            defaults={"address": lk.address, "notes": lk.notes, "updated_by": actor},
        )
        objects_copied += 1

    if suppress_transactions and src_bu.has_posted_transactions:
        objects_skipped += 1

    return new_bu, objects_copied, objects_skipped


def _run_pack_worker(manifest_id: str, *, actor_id: str) -> None:
    try:
        close_old_connections()
        _process_pack_job(manifest_id=manifest_id, actor_id=actor_id)
    finally:
        close_old_connections()


def _process_pack_job(*, manifest_id: str, actor_id: str) -> PackManifest:
    from django.contrib.auth import get_user_model

    User = get_user_model()
    actor = User.objects.filter(id=actor_id).first()

    manifest = PackManifest.objects.select_related(
        "operation_job", "domain", "source_group", "source_bu", "target_group"
    ).get(id=manifest_id)
    op_job = manifest.operation_job
    domain = manifest.domain
    target_group = manifest.target_group
    src_group = manifest.source_group
    codes = manifest.source_bu_codes or []
    units = list(
        BusinessUnit.objects.filter(domain=domain, group=src_group, code__in=codes)
        .select_related("group", "config")
        .order_by("code")
    )

    locks = _acquire_pack_locks(domain=domain, units=units, target_group=target_group, actor=actor, comment=manifest.comment)
    try:
        now = timezone.now()
        op_job.status = OperationJobStatus.PREPARING
        op_job.stage = "Capturing Domain snapshot & preparing Pack Manifest"
        op_job.progress_percent = 15
        op_job.started_at = now
        op_job.records_total = len(units)
        op_job.save(update_fields=["status", "stage", "progress_percent", "started_at", "records_total"])

        domain_snap = domain.build_snapshot() if target_group.group_type == GroupType.PACKED_STORE else {}
        if target_group.group_type == GroupType.PACKED_STORE:
            target_group.domain_snapshot = domain_snap
            target_group.snapshot_captured_at = now
            target_group.save(update_fields=["domain_snapshot", "snapshot_captured_at", "updated_at"])

        reporting_snap = {}
        if manifest.reporting_backup_set:
            reporting_snap = {
                "captured_at": now.isoformat(),
                "units": [
                    {
                        "code": u.code,
                        "name": u.name,
                        "setup_status": u.setup_status,
                        "pivot_currency": get_or_create_bu_config(u).pivot_currency,
                        "v1_currency_code": get_or_create_bu_config(u).v1_currency_code,
                    }
                    for u in units
                ],
                "report_models_slot": "Metadata captured; report model binaries managed by Phase 7/8 Reporting.",
            }

        op_job.status = OperationJobStatus.RUNNING
        op_job.stage = "Packing Business Units into destination group"
        op_job.progress_percent = 40
        op_job.save(update_fields=["status", "stage", "progress_percent"])

        total_copied = 0
        total_skipped = 0
        packed_ids: list[str] = []
        unit_results: list[dict] = []

        with transaction.atomic():
            for idx, u in enumerate(units, start=1):
                new_bu, copied_cnt, skipped_cnt = _copy_single_unit_into_store(
                    src_bu=u,
                    target_group=target_group,
                    domain=domain,
                    suppress_transactions=manifest.suppress_transactions,
                    reporting_backup_set=manifest.reporting_backup_set,
                    pack_code=manifest.pack_code,
                    domain_snapshot=domain_snap,
                    actor=actor,
                )
                total_copied += copied_cnt
                total_skipped += skipped_cnt
                packed_ids.append(str(new_bu.id))
                unit_results.append(
                    {
                        "source_bu_id": str(u.id),
                        "source_code": u.code,
                        "packed_bu_id": str(new_bu.id),
                        "packed_code": new_bu.code,
                        "status": new_bu.connection_status,
                        "objects_copied": copied_cnt,
                        "objects_skipped": skipped_cnt,
                    }
                )
                op_job.records_processed = idx
                op_job.records_succeeded = idx
                op_job.progress_percent = min(90, 40 + int((idx / max(1, len(units))) * 50))
                op_job.save(update_fields=["records_processed", "records_succeeded", "progress_percent"])

            target_group.sync_required = True
            target_group.sync_reason = f"Contains packed BU(s) from {manifest.pack_code}; synchronize before Live conversion."
            target_group.last_action_code = "PACK"
            target_group.last_action_at = timezone.now()
            target_group.last_action_comment = (
                manifest.comment or f"Packed {len(units)} BU(s) ({manifest.pack_code})"
            )[:255]
            target_group.save(
                update_fields=[
                    "sync_required",
                    "sync_reason",
                    "last_action_code",
                    "last_action_at",
                    "last_action_comment",
                    "updated_at",
                ]
            )

            done_at = timezone.now()
            manifest.domain_snapshot = domain_snap
            manifest.reporting_backup_snapshot = reporting_snap
            manifest.packed_bu_ids = packed_ids
            manifest.objects_copied = total_copied
            manifest.objects_skipped = total_skipped
            manifest.unit_results_json = unit_results
            manifest.completed_at = done_at
            manifest.save()

            op_job.status = OperationJobStatus.COMPLETED
            op_job.stage = "Pack Completed"
            op_job.progress_percent = 100
            op_job.completed_at = done_at
            op_job.result_summary_json = {
                "pack_code": manifest.pack_code,
                "target_group": target_group.code,
                "target_group_type": target_group.group_type,
                "units_packed": len(packed_ids),
                "objects_copied": total_copied,
                "objects_skipped": total_skipped,
            }
            op_job.save()

            record_bua_audit(
                entity_type=AuditEntityType.PACK,
                entity_id=str(manifest.id),
                entity_code=target_group.code,
                action_code="PACK",
                action_description=(
                    f"Packed {len(packed_ids)} Live BU(s) ({', '.join(codes)}) into "
                    f"{target_group.get_group_type_display()} '{target_group.code}' ({manifest.pack_code})"
                ),
                operator=actor,
                domain=domain,
                new_values=op_job.result_summary_json,
                comment=manifest.comment or f"Pack {manifest.pack_code}",
                central_event=AuditEvent.BUA_PACKED,
                group_code_snapshot=src_group.code if src_group else "",
                target_group_code=target_group.code,
                source_environment=f"Live / {src_group.code if src_group else ''}",
                target_environment=f"{target_group.get_group_type_display()} / {target_group.code}",
                post_action_status=ConnectionStatus.OFFLINE,
                operation_job_id=op_job.id,
            )

        return manifest
    except Exception as exc:
        op_job.status = OperationJobStatus.FAILED
        op_job.stage = "Pack Failed"
        op_job.error_details = str(exc)
        op_job.completed_at = timezone.now()
        op_job.save(update_fields=["status", "stage", "error_details", "completed_at"])
        raise
    finally:
        _release_locks(locks)


def start_pack_job(
    *,
    source_group_id: str | None = None,
    source_bu_ids: list[str] | None = None,
    target_group_id: str,
    suppress_transactions: bool = False,
    reporting_backup_set: bool = False,
    comment: str = "",
    execute_inline: bool = False,
    actor,
    request=None,
) -> PackManifest:
    validated = validate_pack_request(
        source_group_id=source_group_id,
        source_bu_ids=source_bu_ids,
        target_group_id=target_group_id,
        suppress_transactions=suppress_transactions,
        reporting_backup_set=reporting_backup_set,
        actor=actor,
    )
    if not validated["valid"]:
        msg = validated["issues"][0]
        if "already contains" in msg or "capacity" in msg or "active" in msg:
            raise ConflictError(msg)
        raise ValidationError({"pack": validated["issues"]})

    domain: Domain = validated["domain"]
    src_group: BusinessUnitGroup = validated["source_group"]
    target_group: BusinessUnitGroup = validated["target_group"]
    units: list[BusinessUnit] = validated["source_units"]
    pack_code = _generate_pack_code(domain)

    included = [
        "Business Unit Headers & Status Metadata",
        "Business Unit Setup Configuration (General, Currencies, Ledger Codes)",
        "Business Unit Name (BUN) & Address Links",
        "Balancing & Reference Accounts",
    ]
    if target_group.group_type == GroupType.PACKED_STORE:
        included.append("Domain Reference Snapshot (Packed Store)")
    if not suppress_transactions:
        included.append("Posted Transaction Lineage Flags")
    if reporting_backup_set:
        included.append("Reporting Backup Set Metadata")

    excluded = ["Local Lookup Code Uniqueness Token (cleared on packed copy)"]
    if suppress_transactions:
        excluded.append("Transaction Data (Suppressed by administrator option)")
    if not reporting_backup_set:
        excluded.append("Reporting Backup Set")

    single_src_bu = units[0] if len(units) == 1 else None
    op_job = BUAOperationJob.objects.create(
        operation_type=OperationJobType.PACK,
        organization=domain.organization,
        domain=domain,
        group=target_group,
        business_unit=single_src_bu,
        entity_type_snapshot="GROUP" if len(units) > 1 or source_group_id else "BUSINESS_UNIT",
        entity_code_snapshot=target_group.code,
        entity_name_snapshot=target_group.name,
        status=OperationJobStatus.QUEUED,
        stage="Queued",
        progress_percent=0,
        records_total=len(units),
        warnings_json=validated["warnings"],
        comment=comment[:255] or f"Pack into {target_group.code}",
        requested_by=actor,
    )
    manifest = PackManifest.objects.create(
        operation_job=op_job,
        organization=domain.organization,
        domain=domain,
        source_group=src_group,
        source_bu=single_src_bu,
        target_group=target_group,
        target_group_type=target_group.group_type,
        pack_code=pack_code,
        source_group_code=src_group.code,
        source_bu_codes=[u.code for u in units],
        target_group_code=target_group.code,
        suppress_transactions=bool(suppress_transactions),
        reporting_backup_set=bool(reporting_backup_set),
        included_categories=included,
        excluded_categories=excluded,
        comment=comment[:255],
        requested_by=actor,
    )

    if execute_inline:
        return _process_pack_job(manifest_id=str(manifest.id), actor_id=str(actor.id))

    t = threading.Thread(
        target=_run_pack_worker,
        args=(str(manifest.id),),
        kwargs={"actor_id": str(actor.id)},
        daemon=True,
    )
    t.start()
    return manifest


# ── Part H: Convert Store / Packed Store Group to Live ───────────────────────


def validate_convert_store_to_live(*, group: BusinessUnitGroup, actor) -> dict:
    """Preflight validation before promoting a Store or Packed Store group into Live."""
    _ensure_domain_admin_access(actor, group.domain)
    domain = group.domain
    sweep_expired_operation_locks(domain=domain)

    units = list(
        BusinessUnit.objects.filter(group=group)
        .select_related("config", "archive_source_config")
        .order_by("code")
    )
    checks: list[dict] = []

    is_store = group.group_type in (GroupType.STORE, GroupType.PACKED_STORE)
    checks.append(
        {
            "key": "source_type",
            "label": "Group Is Store or Packed Store",
            "passed": is_store,
            "detail": (
                f"Eligible {group.get_group_type_display()} group."
                if is_store
                else f"Group '{group.code}' is already Live."
            ),
        }
    )

    no_archive_units = not any(
        u.archive_designation == ArchiveDesignation.ARCHIVE or hasattr(u, "archive_source_config")
        for u in units
    )
    checks.append(
        {
            "key": "no_archive_units",
            "label": "No Archive-Designated Units",
            "passed": no_archive_units,
            "detail": (
                "No Archive-designated Business Units in group."
                if no_archive_units
                else "Groups containing Archive Business Units cannot be converted to Live."
            ),
        }
    )

    unsynced_units = [u.code for u in units if u.sync_required]
    synced_ok = (not group.sync_required) and len(unsynced_units) == 0
    checks.append(
        {
            "key": "synchronized",
            "label": "Domain Synchronization Completed",
            "passed": synced_ok,
            "detail": (
                "Group and all contained Business Units are synchronized with Domain."
                if synced_ok
                else f"Run Synchronization first (unsynced: {', '.join(unsynced_units) or group.code})."
            ),
        }
    )

    unit_codes = [u.code for u in units]
    collisions = list(
        BusinessUnit.objects.filter(domain=domain, is_live_environment=True, code__in=unit_codes)
        .exclude(group=group)
        .values_list("code", flat=True)
    ) if unit_codes else []
    checks.append(
        {
            "key": "no_live_collisions",
            "label": "No Live Code Collisions",
            "passed": len(collisions) == 0,
            "detail": (
                "Zero code collisions against existing Live Business Units."
                if not collisions
                else f"Live environment already contains code(s): {', '.join(collisions)}."
            ),
        }
    )

    grp_locked = BusinessUnitOperationLock.objects.filter(group=group, is_active=True).exists()
    unit_locks = BusinessUnitOperationLock.objects.filter(business_unit__in=units, is_active=True).exists()
    running_jobs = BUAOperationJob.objects.filter(
        domain=domain,
        group=group,
        status__in=[
            OperationJobStatus.QUEUED,
            OperationJobStatus.PREPARING,
            OperationJobStatus.VALIDATING,
            OperationJobStatus.RUNNING,
            OperationJobStatus.FINALIZING,
        ],
    ).exists()
    lock_free = not grp_locked and not unit_locks and not running_jobs
    checks.append(
        {
            "key": "lock_free",
            "label": "No Active Locks or Running Jobs",
            "passed": lock_free,
            "detail": "Group and all contained units are lock-free." if lock_free else "Active lock or running BUA job blocks conversion.",
        }
    )

    cutoff = timezone.now() - timedelta(seconds=get_session_idle_timeout_seconds())
    active_sessions = OperatorSession.objects.filter(
        business_unit__in=units,
        is_active=True,
        last_heartbeat_at__gte=cutoff,
    ).count()
    checks.append(
        {
            "key": "no_active_sessions",
            "label": "No Active Operator Sessions",
            "passed": active_sessions == 0,
            "detail": "0 active operator sessions." if active_sessions == 0 else f"{active_sessions} active session(s) must disconnect.",
        }
    )

    return {
        "group": {
            "id": str(group.id),
            "code": group.code,
            "name": group.name,
            "group_type": group.group_type,
            "group_type_display": group.get_group_type_display(),
            "unit_count": len(units),
        },
        "checks": checks,
        "can_convert": all(c["passed"] for c in checks),
        "post_conversion_note": (
            "On conversion, the group becomes Live in OFFLINE status and all contained Business Units remain OFFLINE "
            "until an authorized administrator explicitly puts them Online."
        ),
    }


@transaction.atomic
def convert_store_group_to_live(
    *,
    group: BusinessUnitGroup,
    confirm_convert: bool = False,
    comment: str = "",
    actor,
    request=None,
) -> dict:
    """Atomically convert an eligible, synchronized Store / Packed Store group into a Live group (all units OFFLINE)."""
    locked_group = BusinessUnitGroup.objects.select_for_update().select_related("domain", "domain__organization").get(
        pk=group.pk
    )
    _ensure_domain_admin_access(actor, locked_group.domain)
    if not confirm_convert:
        raise ValidationError({"confirm_convert": "Explicit confirmation is required to convert a Store group to Live."})

    validation = validate_convert_store_to_live(group=locked_group, actor=actor)
    if not validation["can_convert"]:
        failed = [c["detail"] for c in validation["checks"] if not c["passed"]]
        first_msg = failed[0] if failed else "Conversion preconditions failed."
        if any(c["key"] in ("synchronized", "no_live_collisions", "lock_free", "no_active_sessions", "no_archive_units") and not c["passed"] for c in validation["checks"]):
            raise ConflictError(first_msg)
        raise ValidationError({"convert": failed})

    prev_type = locked_group.group_type
    prev_status = locked_group.connection_status
    now = timezone.now()
    action_comment = comment.strip() or f"Converted {locked_group.get_group_type_display()} '{locked_group.code}' to Live (Offline)"

    units = list(BusinessUnit.objects.select_for_update().filter(group=locked_group).order_by("code"))
    locked_group.group_type = GroupType.LIVE
    locked_group.connection_status = ConnectionStatus.OFFLINE
    locked_group.last_action_code = "CONVERTED"
    locked_group.last_action_at = now
    locked_group.last_action_comment = action_comment[:255]
    locked_group.save(
        update_fields=[
            "group_type",
            "connection_status",
            "last_action_code",
            "last_action_at",
            "last_action_comment",
            "updated_at",
        ]
    )

    for u in units:
        u.is_live_environment = True
        u.connection_status = ConnectionStatus.OFFLINE
        u.last_action_code = "CONVERTED"
        u.last_action_at = now
        u.last_action_comment = action_comment[:255]
        u.save(
            update_fields=[
                "is_live_environment",
                "connection_status",
                "last_action_code",
                "last_action_at",
                "last_action_comment",
                "updated_at",
            ]
        )

    # Post-conversion referential integrity re-verification inside transaction
    dup_live = (
        BusinessUnit.objects.filter(
            domain=locked_group.domain,
            is_live_environment=True,
            code__in=[u.code for u in units],
        )
        .exclude(group=locked_group)
        .exists()
    )
    if dup_live:
        raise ConflictError("Post-conversion integrity check detected a duplicate Live Business Unit code; rolling back.")

    op_job = BUAOperationJob.objects.create(
        operation_type=OperationJobType.CONVERT_GROUP,
        organization=locked_group.domain.organization,
        domain=locked_group.domain,
        group=locked_group,
        entity_type_snapshot="GROUP",
        entity_code_snapshot=locked_group.code,
        entity_name_snapshot=locked_group.name,
        status=OperationJobStatus.COMPLETED,
        stage="Conversion Completed (Offline)",
        progress_percent=100,
        records_total=len(units),
        records_processed=len(units),
        records_succeeded=len(units),
        result_summary_json={
            "previous_group_type": prev_type,
            "new_group_type": GroupType.LIVE,
            "converted_units": [u.code for u in units],
            "post_conversion_status": ConnectionStatus.OFFLINE,
        },
        comment=action_comment[:255],
        requested_by=actor,
        started_at=now,
        completed_at=now,
    )

    record_bua_audit(
        entity_type=AuditEntityType.CONVERT_GROUP,
        entity_id=str(locked_group.id),
        entity_code=locked_group.code,
        action_code="CONVERTED",
        action_description=(
            f"Converted {prev_type} group '{locked_group.code}' ({len(units)} unit(s)) to Live (kept Offline)"
        ),
        operator=actor,
        domain=locked_group.domain,
        previous_values={"group_type": prev_type, "connection_status": prev_status},
        new_values={
            "group_type": GroupType.LIVE,
            "connection_status": ConnectionStatus.OFFLINE,
            "converted_units": [u.code for u in units],
        },
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_CONVERTED_TO_LIVE,
        group_code_snapshot=locked_group.code,
        source_environment=f"{prev_type} / {locked_group.code}",
        target_environment=f"Live / {locked_group.code}",
        post_action_status=ConnectionStatus.OFFLINE,
        operation_job_id=op_job.id,
    )

    return {
        "group_id": str(locked_group.id),
        "group_code": locked_group.code,
        "group_type": locked_group.group_type,
        "connection_status": locked_group.connection_status,
        "converted_unit_count": len(units),
        "converted_unit_codes": [u.code for u in units],
        "job_id": str(op_job.id),
    }
