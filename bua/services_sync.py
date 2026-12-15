"""
bua/services_sync.py

Phase 6 Extension (Stage 3) — Business Unit Synchronization Engine:
  - Extensible `SyncObjectAdapter` registry for Domain/BU reference-data reconciliation
  - Business Unit and Group-level synchronization analysis (`SyncJob`, `SyncObjectSummary`, `SyncConflictItem`)
  - Object & item-level validation enforcing SunSystems rules (mandatory/referenced IGNORE block,
    CREATE_IN_TARGET existence guard, CREATE_NEW uniqueness/collision guard, MAP_TO_EXISTING target check,
    Document Format BU ownership validation)
  - Individual & bulk conflict resolution with dry-run preview and parent/child reference remapping
  - Atomic, idempotent final execution with exclusive SYNCHRONIZE lock & durable audit logging
"""
from __future__ import annotations

import copy
from abc import ABC, abstractmethod
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from audit.models import AuditEvent

from .models import (
    AccountReference,
    AddressDesignation,
    AddressRecord,
    AuditEntityType,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitConfig,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    BusinessUnitOperationLock,
    CurrencyCode,
    CurrencyDailyRate,
    CurrencyPeriodRate,
    DataAccessGroup,
    Domain,
    FinancialCalendar,
    GroupType,
    OperationJobStatus,
    OperationJobType,
    OperationLockType,
    PaymentMethod,
    PaymentTermsGroup,
    SyncConflictItem,
    SyncJob,
    SyncObjectResult,
    SyncObjectSummary,
    SyncResolutionChoice,
    SyncStatus,
    SyncTargetMode,
)
from .permissions import scope_business_units_for_user
from .services import ConflictError, _ensure_domain_admin_access, get_or_create_bu_config, record_bua_audit
from .services_access import sweep_expired_operation_locks


# ── Helpers & Locking ────────────────────────────────────────────────────────


def _compute_diff_fields(source_payload: dict, target_payload: dict, keys: list[str]) -> list[dict]:
    diffs = []
    for k in keys:
        sv = source_payload.get(k)
        tv = target_payload.get(k)
        if sv != tv:
            diffs.append({"field": k, "source": sv, "target": tv})
    return diffs


def _acquire_sync_locks(*, domain: Domain, units: list[BusinessUnit], actor, comment: str = "") -> list[BusinessUnitOperationLock]:
    sweep_expired_operation_locks(domain=domain)
    now = timezone.now()
    expires = now + timedelta(minutes=15)
    locks: list[BusinessUnitOperationLock] = []
    for bu in units:
        active = BusinessUnitOperationLock.objects.filter(business_unit=bu, is_active=True).first()
        if active is not None:
            # Release already acquired locks cleanly before failing
            for lk in locks:
                lk.is_active = False
                lk.released_at = now
                lk.save(update_fields=["is_active", "released_at"])
            raise ConflictError(
                f"Business unit '{bu.code}' is currently locked by an active {active.operation_type} operation."
            )
        try:
            lock = BusinessUnitOperationLock.objects.create(
                domain=domain,
                business_unit=bu,
                operation_type=OperationLockType.SYNCHRONIZE,
                locked_by=actor,
                expires_at=expires,
                notes=comment[:255] or "Business Unit Synchronization",
                is_active=True,
            )
            locks.append(lock)
        except IntegrityError:
            for lk in locks:
                lk.is_active = False
                lk.released_at = now
                lk.save(update_fields=["is_active", "released_at"])
            raise ConflictError(f"Business unit '{bu.code}' already holds an exclusive operation lock.")
    return locks


def _release_sync_locks(locks: list[BusinessUnitOperationLock]) -> None:
    if not locks:
        return
    now = timezone.now()
    lock_ids = [lk.id for lk in locks]
    BusinessUnitOperationLock.objects.filter(id__in=lock_ids, is_active=True).update(
        is_active=False,
        released_at=now,
    )


def _source_snapshot_for_unit(*, bu: BusinessUnit, domain: Domain, target_mode: str) -> dict:
    """
    Collect effective source comparison snapshot from BU `copy_metadata["source_snapshot"]`
    and, when Packed Store / PACKED_SNAPSHOT mode is active, the group's `domain_snapshot`.
    """
    meta = bu.copy_metadata or {}
    bu_snap = meta.get("source_snapshot") if isinstance(meta.get("source_snapshot"), dict) else {}
    grp_snap = {}
    if target_mode == SyncTargetMode.PACKED_SNAPSHOT or bu.group.group_type == GroupType.PACKED_STORE:
        if isinstance(bu.group.domain_snapshot, dict):
            grp_snap = bu.group.domain_snapshot
    merged: dict = {}
    for k, v in grp_snap.items():
        merged[k] = copy.deepcopy(v)
    for k, v in bu_snap.items():
        merged[k] = copy.deepcopy(v)
    if "document_formats" not in merged and isinstance(meta.get("document_formats"), list):
        merged["document_formats"] = copy.deepcopy(meta.get("document_formats"))
    return merged


# ── Extensible Sync Object Adapter Registry ──────────────────────────────────


class SyncObjectAdapter(ABC):
    """Base contract for any Domain/BU master-data object reconciled during Synchronization."""

    object_type: str = ""
    object_label: str = ""

    @abstractmethod
    def analyze_unit(
        self,
        *,
        bu: BusinessUnit,
        domain: Domain,
        source_snapshot: dict,
    ) -> dict:
        """
        Return:
          {
            "clean_count": int,
            "reserved_count": int,
            "conflicts": [dict(...)],
          }
        """

    @abstractmethod
    def target_codes(self, *, domain: Domain) -> set[str]:
        """Return currently valid record codes in the Target Domain."""

    def validate_item(
        self,
        *,
        item: SyncConflictItem,
        domain: Domain,
        all_items: list[SyncConflictItem],
    ) -> tuple[str, str]:
        """Optional adapter-specific validation beyond standard rules."""
        return (SyncObjectResult.PASSED, "")

    @abstractmethod
    def apply_item(
        self,
        *,
        item: SyncConflictItem,
        domain: Domain,
        actor,
    ) -> dict:
        """Apply resolved decision atomically inside `SyncJob` execution."""


class CurrencyCodeSyncAdapter(SyncObjectAdapter):
    object_type = "CURRENCY_CODE"
    object_label = "Currency Codes"

    def target_codes(self, *, domain: Domain) -> set[str]:
        return set(CurrencyCode.objects.filter(domain=domain).values_list("code", flat=True))

    def _children_preview(self, *, domain: Domain, code: str) -> list[dict]:
        period_cnt = CurrencyPeriodRate.objects.filter(domain=domain).filter(
            from_currency=code
        ).count() + CurrencyPeriodRate.objects.filter(domain=domain, to_currency=code).exclude(
            from_currency=code
        ).count()
        daily_cnt = CurrencyDailyRate.objects.filter(domain=domain).filter(
            from_currency=code
        ).count() + CurrencyDailyRate.objects.filter(domain=domain, to_currency=code).exclude(
            from_currency=code
        ).count()
        children = []
        if period_cnt:
            children.append({"type": "CurrencyPeriodRate", "count": period_cnt, "code": code})
        if daily_cnt:
            children.append({"type": "CurrencyDailyRate", "count": daily_cnt, "code": code})
        return children

    def analyze_unit(self, *, bu: BusinessUnit, domain: Domain, source_snapshot: dict) -> dict:
        cfg = get_or_create_bu_config(bu)
        target_map = {
            c.code: {
                "code": c.code,
                "name": c.name,
                "decimal_places": c.decimal_places,
                "is_active": c.is_active,
            }
            for c in CurrencyCode.objects.filter(domain=domain).order_by("code")
        }
        available_codes = sorted(target_map.keys())
        snap_rows = {
            (r.get("code") or "").strip().upper(): r
            for r in (source_snapshot.get("currency_codes") or [])
            if isinstance(r, dict) and (r.get("code") or "").strip()
        }

        referenced_codes: dict[str, bool] = {}
        if cfg.v1_currency_code:
            referenced_codes[cfg.v1_currency_code.upper()] = True
        if cfg.v3_value_type != "NOT_DEFINED" and cfg.v3_currency_code:
            referenced_codes[cfg.v3_currency_code.upper()] = True
        if cfg.v4_enabled and cfg.v4_currency_code:
            referenced_codes[cfg.v4_currency_code.upper()] = False
        if cfg.v5_enabled and cfg.v5_currency_code:
            referenced_codes[cfg.v5_currency_code.upper()] = False

        all_codes = sorted(set(referenced_codes.keys()) | set(snap_rows.keys()))
        clean_count = 0
        reserved_count = 0
        conflicts = []

        for code in all_codes:
            is_mandatory = referenced_codes.get(code, False)
            src_row = snap_rows.get(code)
            tgt_row = target_map.get(code)
            is_reserved = bool(src_row and src_row.get("is_reserved")) or code == "ZZZ"
            if is_reserved:
                reserved_count += 1

            if src_row is None:
                src_row = {
                    "code": code,
                    "name": tgt_row["name"] if tgt_row else f"{code} Currency",
                    "decimal_places": tgt_row["decimal_places"] if tgt_row else 2,
                    "is_active": True,
                }
            else:
                src_row = {
                    "code": code,
                    "name": (src_row.get("name") or f"{code} Currency").strip(),
                    "decimal_places": int(src_row.get("decimal_places", 2)),
                    "is_active": bool(src_row.get("is_active", True)),
                }

            if tgt_row is None:
                conflicts.append(
                    {
                        "object_type": self.object_type,
                        "object_label": self.object_label,
                        "record_code": code,
                        "parent_record_code": "",
                        "is_mandatory": is_mandatory,
                        "is_reserved": is_reserved,
                        "referenced_by_mandatory": is_mandatory,
                        "exists_in_target": False,
                        "source_payload": src_row,
                        "target_payload": {},
                        "diff_fields": [
                            {"field": "existence", "source": "Present in BU / Snapshot", "target": "Missing in Target Domain"}
                        ],
                        "children_preview": self._children_preview(domain=domain, code=code),
                        "available_target_codes": available_codes,
                        "proposed_resolution": SyncResolutionChoice.CREATE_IN_TARGET,
                    }
                )
            else:
                diffs = _compute_diff_fields(src_row, tgt_row, ["name", "decimal_places", "is_active"])
                if diffs:
                    conflicts.append(
                        {
                            "object_type": self.object_type,
                            "object_label": self.object_label,
                            "record_code": code,
                            "parent_record_code": "",
                            "is_mandatory": is_mandatory,
                            "is_reserved": is_reserved,
                            "referenced_by_mandatory": is_mandatory,
                            "exists_in_target": True,
                            "source_payload": src_row,
                            "target_payload": tgt_row,
                            "diff_fields": diffs,
                            "children_preview": self._children_preview(domain=domain, code=code),
                            "available_target_codes": available_codes,
                            "proposed_resolution": SyncResolutionChoice.USE_SOURCE,
                        }
                    )
                else:
                    clean_count += 1

        return {"clean_count": clean_count, "reserved_count": reserved_count, "conflicts": conflicts}

    def apply_item(self, *, item: SyncConflictItem, domain: Domain, actor) -> dict:
        bu = item.business_unit
        res = item.resolution
        src = item.source_payload or {}
        dec = min(3, max(0, int(src.get("decimal_places", 2))))
        if res == SyncResolutionChoice.USE_TARGET:
            obj, _ = CurrencyCode.objects.update_or_create(
                domain=domain,
                code=item.record_code,
                defaults={
                    "name": (src.get("name") or f"{item.record_code} Currency")[:100],
                    "decimal_places": dec,
                    "is_active": bool(src.get("is_active", True)),
                },
            )
            return {"action": "OVERWROTE_TARGET", "code": obj.code}
        if res == SyncResolutionChoice.CREATE_IN_TARGET:
            obj, created = CurrencyCode.objects.get_or_create(
                domain=domain,
                code=item.record_code,
                defaults={
                    "name": (src.get("name") or f"{item.record_code} Currency")[:100],
                    "decimal_places": dec,
                    "is_active": bool(src.get("is_active", True)),
                },
            )
            return {"action": "CREATED_IN_TARGET" if created else "ALREADY_EXISTS", "code": obj.code}
        if res == SyncResolutionChoice.CREATE_NEW:
            new_code = item.new_target_code.strip().upper()
            tpl = item.target_payload or src
            obj, _ = CurrencyCode.objects.get_or_create(
                domain=domain,
                code=new_code,
                defaults={
                    "name": (tpl.get("name") or f"{new_code} Currency")[:100],
                    "decimal_places": min(3, max(0, int(tpl.get("decimal_places", 2)))),
                    "is_active": True,
                },
            )
            if bu:
                self._remap_bu_currency(bu=bu, old_code=item.record_code, new_code=obj.code)
            return {"action": "CREATED_NEW_AND_REMAPPED", "code": obj.code}
        if res == SyncResolutionChoice.MAP_TO_EXISTING:
            target_code = item.mapped_target_code.strip().upper()
            if bu:
                self._remap_bu_currency(bu=bu, old_code=item.record_code, new_code=target_code)
            return {"action": "MAPPED_TO_EXISTING", "code": target_code}
        if res == SyncResolutionChoice.USE_SOURCE:
            return {"action": "RETAINED_TARGET", "code": item.record_code}
        return {"action": "IGNORED", "code": item.record_code}

    def _remap_bu_currency(self, *, bu: BusinessUnit, old_code: str, new_code: str) -> None:
        cfg = get_or_create_bu_config(bu)
        changed = []
        for field in ("v1_currency_code", "v3_currency_code", "v4_currency_code", "v5_currency_code"):
            if (getattr(cfg, field) or "").upper() == old_code.upper():
                setattr(cfg, field, new_code)
                changed.append(field)
        if changed:
            cfg.save(update_fields=changed + ["updated_at"])


class FinancialCalendarSyncAdapter(SyncObjectAdapter):
    object_type = "FINANCIAL_CALENDAR"
    object_label = "Financial Calendars"

    def target_codes(self, *, domain: Domain) -> set[str]:
        return set(FinancialCalendar.objects.filter(domain=domain).values_list("code", flat=True))

    def analyze_unit(self, *, bu: BusinessUnit, domain: Domain, source_snapshot: dict) -> dict:
        cfg = get_or_create_bu_config(bu)
        target_map = {
            fc.code: {
                "code": fc.code,
                "name": fc.name,
                "fiscal_year": fc.fiscal_year,
                "period_count": fc.period_count,
                "is_active": fc.is_active,
            }
            for fc in FinancialCalendar.objects.filter(domain=domain).order_by("code")
        }
        available_codes = sorted(target_map.keys())
        snap_rows = {
            (r.get("code") or "").strip().upper(): r
            for r in (source_snapshot.get("financial_calendars") or [])
            if isinstance(r, dict) and (r.get("code") or "").strip()
        }

        referenced_code = cfg.financial_calendar.code if cfg.financial_calendar_id else None
        all_codes = sorted(set(([referenced_code] if referenced_code else [])) | set(snap_rows.keys()))
        clean_count = 0
        conflicts = []

        for code in all_codes:
            is_mandatory = bool(referenced_code and code == referenced_code)
            src_row = snap_rows.get(code)
            tgt_row = target_map.get(code)
            if src_row is None and cfg.financial_calendar_id and cfg.financial_calendar.code == code:
                fc = cfg.financial_calendar
                src_row = {
                    "code": fc.code,
                    "name": fc.name,
                    "fiscal_year": fc.fiscal_year,
                    "period_count": fc.period_count,
                    "is_active": fc.is_active,
                }
            elif src_row is not None:
                src_row = {
                    "code": code,
                    "name": (src_row.get("name") or f"Calendar {code}").strip(),
                    "fiscal_year": int(src_row.get("fiscal_year", 2026)),
                    "period_count": int(src_row.get("period_count", 12)),
                    "is_active": bool(src_row.get("is_active", True)),
                }

            if tgt_row is None and src_row is not None:
                conflicts.append(
                    {
                        "object_type": self.object_type,
                        "object_label": self.object_label,
                        "record_code": code,
                        "parent_record_code": "",
                        "is_mandatory": is_mandatory,
                        "is_reserved": False,
                        "referenced_by_mandatory": is_mandatory,
                        "exists_in_target": False,
                        "source_payload": src_row,
                        "target_payload": {},
                        "diff_fields": [
                            {"field": "existence", "source": "Present in Snapshot", "target": "Missing in Target Domain"}
                        ],
                        "children_preview": [],
                        "available_target_codes": available_codes,
                        "proposed_resolution": SyncResolutionChoice.CREATE_IN_TARGET,
                    }
                )
            elif tgt_row is not None and src_row is not None:
                diffs = _compute_diff_fields(src_row, tgt_row, ["name", "fiscal_year", "period_count", "is_active"])
                if diffs:
                    conflicts.append(
                        {
                            "object_type": self.object_type,
                            "object_label": self.object_label,
                            "record_code": code,
                            "parent_record_code": "",
                            "is_mandatory": is_mandatory,
                            "is_reserved": False,
                            "referenced_by_mandatory": is_mandatory,
                            "exists_in_target": True,
                            "source_payload": src_row,
                            "target_payload": tgt_row,
                            "diff_fields": diffs,
                            "children_preview": [],
                            "available_target_codes": available_codes,
                            "proposed_resolution": SyncResolutionChoice.USE_SOURCE,
                        }
                    )
                else:
                    clean_count += 1

        return {"clean_count": clean_count, "reserved_count": 0, "conflicts": conflicts}

    def apply_item(self, *, item: SyncConflictItem, domain: Domain, actor) -> dict:
        bu = item.business_unit
        res = item.resolution
        src = item.source_payload or {}
        if res == SyncResolutionChoice.USE_TARGET:
            obj, _ = FinancialCalendar.objects.update_or_create(
                domain=domain,
                code=item.record_code,
                defaults={
                    "name": (src.get("name") or f"Calendar {item.record_code}")[:150],
                    "fiscal_year": int(src.get("fiscal_year", 2026)),
                    "period_count": min(999, max(1, int(src.get("period_count", 12)))),
                    "is_active": bool(src.get("is_active", True)),
                },
            )
            return {"action": "OVERWROTE_TARGET", "code": obj.code}
        if res == SyncResolutionChoice.CREATE_IN_TARGET:
            obj, _ = FinancialCalendar.objects.get_or_create(
                domain=domain,
                code=item.record_code,
                defaults={
                    "name": (src.get("name") or f"Calendar {item.record_code}")[:150],
                    "fiscal_year": int(src.get("fiscal_year", 2026)),
                    "period_count": min(999, max(1, int(src.get("period_count", 12)))),
                    "is_active": bool(src.get("is_active", True)),
                },
            )
            return {"action": "CREATED_IN_TARGET", "code": obj.code}
        if res == SyncResolutionChoice.CREATE_NEW:
            new_code = item.new_target_code.strip().upper()
            tpl = item.target_payload or src
            obj, _ = FinancialCalendar.objects.get_or_create(
                domain=domain,
                code=new_code,
                defaults={
                    "name": (tpl.get("name") or f"Calendar {new_code}")[:150],
                    "fiscal_year": int(tpl.get("fiscal_year", 2026)),
                    "period_count": min(999, max(1, int(tpl.get("period_count", 12)))),
                    "is_active": True,
                },
            )
            if bu:
                cfg = get_or_create_bu_config(bu)
                cfg.financial_calendar = obj
                cfg.max_periods = obj.period_count
                cfg.save(update_fields=["financial_calendar", "max_periods", "updated_at"])
            return {"action": "CREATED_NEW_AND_REMAPPED", "code": obj.code}
        if res == SyncResolutionChoice.MAP_TO_EXISTING:
            obj = FinancialCalendar.objects.get(domain=domain, code=item.mapped_target_code.strip().upper())
            if bu:
                cfg = get_or_create_bu_config(bu)
                cfg.financial_calendar = obj
                cfg.max_periods = obj.period_count
                cfg.save(update_fields=["financial_calendar", "max_periods", "updated_at"])
            return {"action": "MAPPED_TO_EXISTING", "code": obj.code}
        return {"action": "RETAINED_TARGET" if res == SyncResolutionChoice.USE_SOURCE else "IGNORED", "code": item.record_code}


class DataAccessGroupSyncAdapter(SyncObjectAdapter):
    object_type = "DATA_ACCESS_GROUP"
    object_label = "Data Access Groups"

    def target_codes(self, *, domain: Domain) -> set[str]:
        return set(DataAccessGroup.objects.filter(domain=domain).values_list("code", flat=True))

    def analyze_unit(self, *, bu: BusinessUnit, domain: Domain, source_snapshot: dict) -> dict:
        target_objs = {
            d.code: d for d in DataAccessGroup.objects.filter(domain=domain).prefetch_related("memberships__user")
        }
        available_codes = sorted(target_objs.keys())
        snap_rows = {
            (r.get("code") or "").strip().upper(): r
            for r in (source_snapshot.get("data_access_groups") or [])
            if isinstance(r, dict) and (r.get("code") or "").strip()
        }
        ref_code = bu.data_access_group.code if bu.data_access_group_id else None
        all_codes = sorted(set(([ref_code] if ref_code else [])) | set(snap_rows.keys()))
        clean_count = 0
        conflicts = []

        for code in all_codes:
            tgt_obj = target_objs.get(code)
            tgt_row = (
                {
                    "code": tgt_obj.code,
                    "name": tgt_obj.name,
                    "description": tgt_obj.description,
                    "is_active": tgt_obj.is_active,
                }
                if tgt_obj
                else None
            )
            children = (
                [{"type": "Member", "email": m.user.email} for m in tgt_obj.memberships.all()[:10]]
                if tgt_obj
                else []
            )
            src_row = snap_rows.get(code)
            if src_row is None and bu.data_access_group_id and bu.data_access_group.code == code:
                d = bu.data_access_group
                src_row = {"code": d.code, "name": d.name, "description": d.description, "is_active": d.is_active}
            elif src_row is not None:
                src_row = {
                    "code": code,
                    "name": (src_row.get("name") or code).strip(),
                    "description": (src_row.get("description") or "").strip(),
                    "is_active": bool(src_row.get("is_active", True)),
                }

            if tgt_row is None and src_row is not None:
                conflicts.append(
                    {
                        "object_type": self.object_type,
                        "object_label": self.object_label,
                        "record_code": code,
                        "parent_record_code": "",
                        "is_mandatory": False,
                        "is_reserved": False,
                        "referenced_by_mandatory": False,
                        "exists_in_target": False,
                        "source_payload": src_row,
                        "target_payload": {},
                        "diff_fields": [
                            {"field": "existence", "source": "Present in Snapshot", "target": "Missing in Target Domain"}
                        ],
                        "children_preview": children,
                        "available_target_codes": available_codes,
                        "proposed_resolution": SyncResolutionChoice.CREATE_IN_TARGET,
                    }
                )
            elif tgt_row is not None and src_row is not None:
                diffs = _compute_diff_fields(src_row, tgt_row, ["name", "description", "is_active"])
                if diffs:
                    conflicts.append(
                        {
                            "object_type": self.object_type,
                            "object_label": self.object_label,
                            "record_code": code,
                            "parent_record_code": "",
                            "is_mandatory": False,
                            "is_reserved": False,
                            "referenced_by_mandatory": False,
                            "exists_in_target": True,
                            "source_payload": src_row,
                            "target_payload": tgt_row,
                            "diff_fields": diffs,
                            "children_preview": children,
                            "available_target_codes": available_codes,
                            "proposed_resolution": SyncResolutionChoice.USE_SOURCE,
                        }
                    )
                else:
                    clean_count += 1

        return {"clean_count": clean_count, "reserved_count": 0, "conflicts": conflicts}

    def apply_item(self, *, item: SyncConflictItem, domain: Domain, actor) -> dict:
        bu = item.business_unit
        res = item.resolution
        src = item.source_payload or {}
        if res in (SyncResolutionChoice.USE_TARGET, SyncResolutionChoice.CREATE_IN_TARGET):
            obj, _ = DataAccessGroup.objects.update_or_create(
                domain=domain,
                code=item.record_code,
                defaults={
                    "name": (src.get("name") or item.record_code)[:150],
                    "description": src.get("description", "") or "",
                    "is_active": bool(src.get("is_active", True)),
                },
            )
            if bu and bu.data_access_group_id is None and item.exists_in_target is False:
                bu.data_access_group = obj
                bu.save(update_fields=["data_access_group", "updated_at"])
            return {"action": "APPLIED", "code": obj.code}
        if res == SyncResolutionChoice.CREATE_NEW:
            new_code = item.new_target_code.strip().upper()
            tpl = item.target_payload or src
            obj, _ = DataAccessGroup.objects.get_or_create(
                domain=domain,
                code=new_code,
                defaults={
                    "name": (tpl.get("name") or new_code)[:150],
                    "description": tpl.get("description", "") or "",
                    "is_active": True,
                },
            )
            if bu:
                bu.data_access_group = obj
                bu.save(update_fields=["data_access_group", "updated_at"])
            return {"action": "CREATED_NEW_AND_REMAPPED", "code": obj.code}
        if res == SyncResolutionChoice.MAP_TO_EXISTING:
            obj = DataAccessGroup.objects.get(domain=domain, code=item.mapped_target_code.strip().upper())
            if bu:
                bu.data_access_group = obj
                bu.save(update_fields=["data_access_group", "updated_at"])
            return {"action": "MAPPED_TO_EXISTING", "code": obj.code}
        return {"action": "RETAINED_TARGET" if res == SyncResolutionChoice.USE_SOURCE else "IGNORED", "code": item.record_code}


class AccountReferenceSyncAdapter(SyncObjectAdapter):
    object_type = "ACCOUNT_REFERENCE"
    object_label = "Balancing & Reference Accounts"

    def target_codes(self, *, domain: Domain) -> set[str]:
        return set(
            AccountReference.objects.filter(domain=domain, business_unit__isnull=True).values_list(
                "account_code", flat=True
            )
        )

    def analyze_unit(self, *, bu: BusinessUnit, domain: Domain, source_snapshot: dict) -> dict:
        cfg = get_or_create_bu_config(bu)
        target_map = {
            a.account_code: {
                "account_code": a.account_code,
                "name": a.name,
                "account_type": a.account_type,
                "is_memo": a.is_memo,
                "is_active": a.is_active,
            }
            for a in AccountReference.objects.filter(domain=domain, business_unit__isnull=True).order_by("account_code")
        }
        available_codes = sorted(target_map.keys())
        bu_map = {
            a.account_code: {
                "account_code": a.account_code,
                "name": a.name,
                "account_type": a.account_type,
                "is_memo": a.is_memo,
                "is_active": a.is_active,
            }
            for a in AccountReference.objects.filter(domain=domain, business_unit=bu).order_by("account_code")
        }
        snap_rows = {
            (r.get("account_code") or "").strip().upper(): r
            for r in (source_snapshot.get("account_references") or [])
            if isinstance(r, dict) and (r.get("account_code") or "").strip()
        }

        mandatory_codes: set[str] = set()
        if cfg.v1_balancing_mode == "AUTOMATIC":
            mandatory_codes.update(x.upper() for x in (cfg.v1_credit_account, cfg.v1_debit_account) if x)
        if cfg.v2_balancing_mode == "MANUAL":
            mandatory_codes.update(x.upper() for x in (cfg.v2_credit_account, cfg.v2_debit_account) if x)
        if cfg.v3_balancing_mode == "AUTOMATIC":
            mandatory_codes.update(x.upper() for x in (cfg.v3_credit_account, cfg.v3_debit_account) if x)
        if cfg.v4_enabled and cfg.v4_balancing_mode == "AUTOMATIC":
            mandatory_codes.update(x.upper() for x in (cfg.v4_credit_account, cfg.v4_debit_account) if x)

        all_codes = sorted(set(bu_map.keys()) | set(snap_rows.keys()) | mandatory_codes)
        clean_count = 0
        conflicts = []

        for code in all_codes:
            is_mandatory = code in mandatory_codes
            src_row = snap_rows.get(code) or bu_map.get(code)
            tgt_row = target_map.get(code)
            if src_row is None:
                src_row = {
                    "account_code": code,
                    "name": tgt_row["name"] if tgt_row else f"Balancing Account {code}",
                    "account_type": tgt_row["account_type"] if tgt_row else "EXPENSE",
                    "is_memo": False,
                    "is_active": True,
                }
            else:
                src_row = {
                    "account_code": code,
                    "name": (src_row.get("name") or f"Account {code}").strip(),
                    "account_type": src_row.get("account_type", "EXPENSE"),
                    "is_memo": bool(src_row.get("is_memo", False)),
                    "is_active": bool(src_row.get("is_active", True)),
                }

            if tgt_row is None:
                # If the BU has its own BU-scoped AccountReference matching cleanly and no snapshot drift,
                # still flag Domain reconciliation if Domain-level reference doesn't exist when BU references exist in snap or mandatory.
                if code in snap_rows or is_mandatory:
                    conflicts.append(
                        {
                            "object_type": self.object_type,
                            "object_label": self.object_label,
                            "record_code": code,
                            "parent_record_code": "",
                            "is_mandatory": is_mandatory,
                            "is_reserved": False,
                            "referenced_by_mandatory": is_mandatory,
                            "exists_in_target": False,
                            "source_payload": src_row,
                            "target_payload": {},
                            "diff_fields": [
                                {"field": "existence", "source": "Referenced in BU", "target": "Missing in Target Domain"}
                            ],
                            "children_preview": [],
                            "available_target_codes": available_codes,
                            "proposed_resolution": SyncResolutionChoice.CREATE_IN_TARGET,
                        }
                    )
                else:
                    clean_count += 1
            else:
                diffs = _compute_diff_fields(src_row, tgt_row, ["name", "account_type", "is_memo", "is_active"])
                if diffs:
                    conflicts.append(
                        {
                            "object_type": self.object_type,
                            "object_label": self.object_label,
                            "record_code": code,
                            "parent_record_code": "",
                            "is_mandatory": is_mandatory,
                            "is_reserved": False,
                            "referenced_by_mandatory": is_mandatory,
                            "exists_in_target": True,
                            "source_payload": src_row,
                            "target_payload": tgt_row,
                            "diff_fields": diffs,
                            "children_preview": [],
                            "available_target_codes": available_codes,
                            "proposed_resolution": SyncResolutionChoice.USE_SOURCE,
                        }
                    )
                else:
                    clean_count += 1

        return {"clean_count": clean_count, "reserved_count": 0, "conflicts": conflicts}

    def apply_item(self, *, item: SyncConflictItem, domain: Domain, actor) -> dict:
        bu = item.business_unit
        res = item.resolution
        src = item.source_payload or {}
        if res in (SyncResolutionChoice.USE_TARGET, SyncResolutionChoice.CREATE_IN_TARGET):
            obj, _ = AccountReference.objects.update_or_create(
                domain=domain,
                business_unit=None,
                account_code=item.record_code,
                defaults={
                    "name": (src.get("name") or f"Account {item.record_code}")[:150],
                    "account_type": src.get("account_type", "EXPENSE"),
                    "is_memo": bool(src.get("is_memo", False)),
                    "is_active": bool(src.get("is_active", True)),
                },
            )
            return {"action": "APPLIED", "code": obj.account_code}
        if res == SyncResolutionChoice.CREATE_NEW:
            new_code = item.new_target_code.strip().upper()
            tpl = item.target_payload or src
            obj, _ = AccountReference.objects.get_or_create(
                domain=domain,
                business_unit=None,
                account_code=new_code,
                defaults={
                    "name": (tpl.get("name") or f"Account {new_code}")[:150],
                    "account_type": tpl.get("account_type", "EXPENSE"),
                    "is_memo": bool(tpl.get("is_memo", False)),
                    "is_active": True,
                },
            )
            if bu:
                self._remap_bu_account(bu=bu, old_code=item.record_code, new_code=obj.account_code)
            return {"action": "CREATED_NEW_AND_REMAPPED", "code": obj.account_code}
        if res == SyncResolutionChoice.MAP_TO_EXISTING:
            target_code = item.mapped_target_code.strip().upper()
            if bu:
                self._remap_bu_account(bu=bu, old_code=item.record_code, new_code=target_code)
            return {"action": "MAPPED_TO_EXISTING", "code": target_code}
        if res == SyncResolutionChoice.USE_SOURCE and bu:
            tgt = item.target_payload or {}
            AccountReference.objects.filter(domain=domain, business_unit=bu, account_code=item.record_code).update(
                name=(tgt.get("name") or f"Account {item.record_code}")[:150],
                account_type=tgt.get("account_type", "EXPENSE"),
                is_memo=bool(tgt.get("is_memo", False)),
                is_active=bool(tgt.get("is_active", True)),
            )
            return {"action": "RETAINED_TARGET", "code": item.record_code}
        return {"action": "IGNORED", "code": item.record_code}

    def _remap_bu_account(self, *, bu: BusinessUnit, old_code: str, new_code: str) -> None:
        cfg = get_or_create_bu_config(bu)
        changed = []
        acct_fields = (
            "v1_credit_account",
            "v1_debit_account",
            "v2_credit_account",
            "v2_debit_account",
            "v3_credit_account",
            "v3_debit_account",
            "v4_credit_account",
            "v4_debit_account",
        )
        for field in acct_fields:
            if (getattr(cfg, field) or "").upper() == old_code.upper():
                setattr(cfg, field, new_code)
                changed.append(field)
        if changed:
            cfg.save(update_fields=changed + ["updated_at"])
        AccountReference.objects.filter(domain=bu.domain, business_unit=bu, account_code=old_code).update(
            account_code=new_code
        )


class PaymentTermsGroupSyncAdapter(SyncObjectAdapter):
    object_type = "PAYMENT_TERMS_GROUP"
    object_label = "Payment Terms Groups"

    def target_codes(self, *, domain: Domain) -> set[str]:
        return set(PaymentTermsGroup.objects.filter(domain=domain).values_list("code", flat=True))

    def analyze_unit(self, *, bu: BusinessUnit, domain: Domain, source_snapshot: dict) -> dict:
        target_map = {
            p.code: {"code": p.code, "name": p.name, "description": p.description, "is_active": p.is_active}
            for p in PaymentTermsGroup.objects.filter(domain=domain)
        }
        available_codes = sorted(target_map.keys())
        snap_rows = {
            (r.get("code") or "").strip().upper(): r
            for r in (source_snapshot.get("payment_terms_groups") or [])
            if isinstance(r, dict) and (r.get("code") or "").strip()
        }
        bun = BusinessUnitNameConfig.objects.select_related("payment_terms_group").filter(business_unit=bu).first()
        ref_code = bun.payment_terms_group.code if (bun and bun.payment_terms_group_id) else None
        all_codes = sorted(set(([ref_code] if ref_code else [])) | set(snap_rows.keys()))
        clean_count = 0
        conflicts = []
        for code in all_codes:
            tgt_row = target_map.get(code)
            src_row = snap_rows.get(code)
            if src_row is None and bun and bun.payment_terms_group_id and bun.payment_terms_group.code == code:
                p = bun.payment_terms_group
                src_row = {"code": p.code, "name": p.name, "description": p.description, "is_active": p.is_active}
            elif src_row is not None:
                src_row = {
                    "code": code,
                    "name": (src_row.get("name") or code).strip(),
                    "description": (src_row.get("description") or "").strip(),
                    "is_active": bool(src_row.get("is_active", True)),
                }
            if tgt_row is None and src_row is not None:
                conflicts.append(
                    {
                        "object_type": self.object_type,
                        "object_label": self.object_label,
                        "record_code": code,
                        "parent_record_code": "",
                        "is_mandatory": False,
                        "is_reserved": False,
                        "referenced_by_mandatory": False,
                        "exists_in_target": False,
                        "source_payload": src_row,
                        "target_payload": {},
                        "diff_fields": [
                            {"field": "existence", "source": "Present in Snapshot", "target": "Missing in Target Domain"}
                        ],
                        "children_preview": [],
                        "available_target_codes": available_codes,
                        "proposed_resolution": SyncResolutionChoice.CREATE_IN_TARGET,
                    }
                )
            elif tgt_row is not None and src_row is not None:
                diffs = _compute_diff_fields(src_row, tgt_row, ["name", "description", "is_active"])
                if diffs:
                    conflicts.append(
                        {
                            "object_type": self.object_type,
                            "object_label": self.object_label,
                            "record_code": code,
                            "parent_record_code": "",
                            "is_mandatory": False,
                            "is_reserved": False,
                            "referenced_by_mandatory": False,
                            "exists_in_target": True,
                            "source_payload": src_row,
                            "target_payload": tgt_row,
                            "diff_fields": diffs,
                            "children_preview": [],
                            "available_target_codes": available_codes,
                            "proposed_resolution": SyncResolutionChoice.USE_SOURCE,
                        }
                    )
                else:
                    clean_count += 1
        return {"clean_count": clean_count, "reserved_count": 0, "conflicts": conflicts}

    def apply_item(self, *, item: SyncConflictItem, domain: Domain, actor) -> dict:
        bu = item.business_unit
        res = item.resolution
        src = item.source_payload or {}
        if res in (SyncResolutionChoice.USE_TARGET, SyncResolutionChoice.CREATE_IN_TARGET):
            obj, _ = PaymentTermsGroup.objects.update_or_create(
                domain=domain,
                code=item.record_code,
                defaults={
                    "name": (src.get("name") or item.record_code)[:150],
                    "description": src.get("description", "") or "",
                    "is_active": bool(src.get("is_active", True)),
                },
            )
            return {"action": "APPLIED", "code": obj.code}
        if res == SyncResolutionChoice.CREATE_NEW:
            new_code = item.new_target_code.strip().upper()
            tpl = item.target_payload or src
            obj, _ = PaymentTermsGroup.objects.get_or_create(
                domain=domain,
                code=new_code,
                defaults={"name": (tpl.get("name") or new_code)[:150], "description": tpl.get("description", "") or ""},
            )
            if bu:
                BusinessUnitNameConfig.objects.filter(business_unit=bu).update(payment_terms_group=obj)
            return {"action": "CREATED_NEW_AND_REMAPPED", "code": obj.code}
        if res == SyncResolutionChoice.MAP_TO_EXISTING:
            obj = PaymentTermsGroup.objects.get(domain=domain, code=item.mapped_target_code.strip().upper())
            if bu:
                BusinessUnitNameConfig.objects.filter(business_unit=bu).update(payment_terms_group=obj)
            return {"action": "MAPPED_TO_EXISTING", "code": obj.code}
        return {"action": "RETAINED_TARGET" if res == SyncResolutionChoice.USE_SOURCE else "IGNORED", "code": item.record_code}


class PaymentMethodSyncAdapter(SyncObjectAdapter):
    object_type = "PAYMENT_METHOD"
    object_label = "Payment Methods"

    def target_codes(self, *, domain: Domain) -> set[str]:
        return set(PaymentMethod.objects.filter(domain=domain).values_list("code", flat=True))

    def analyze_unit(self, *, bu: BusinessUnit, domain: Domain, source_snapshot: dict) -> dict:
        target_map = {
            m.code: {"code": m.code, "name": m.name, "direction": m.direction, "is_active": m.is_active}
            for m in PaymentMethod.objects.filter(domain=domain)
        }
        available_codes = sorted(target_map.keys())
        snap_rows = {
            (r.get("code") or "").strip().upper(): r
            for r in (source_snapshot.get("payment_methods") or [])
            if isinstance(r, dict) and (r.get("code") or "").strip()
        }
        bun = BusinessUnitNameConfig.objects.select_related(
            "preferred_payment_method", "payment_receipt_method"
        ).filter(business_unit=bu).first()
        refs = set()
        if bun and bun.preferred_payment_method_id:
            refs.add(bun.preferred_payment_method.code)
        if bun and bun.payment_receipt_method_id:
            refs.add(bun.payment_receipt_method.code)

        all_codes = sorted(refs | set(snap_rows.keys()))
        clean_count = 0
        conflicts = []
        for code in all_codes:
            tgt_row = target_map.get(code)
            src_row = snap_rows.get(code)
            if src_row is None and tgt_row is not None:
                clean_count += 1
                continue
            if src_row is not None:
                src_row = {
                    "code": code,
                    "name": (src_row.get("name") or code).strip(),
                    "direction": src_row.get("direction", "BOTH"),
                    "is_active": bool(src_row.get("is_active", True)),
                }
            if tgt_row is None and src_row is not None:
                conflicts.append(
                    {
                        "object_type": self.object_type,
                        "object_label": self.object_label,
                        "record_code": code,
                        "parent_record_code": "",
                        "is_mandatory": False,
                        "is_reserved": False,
                        "referenced_by_mandatory": False,
                        "exists_in_target": False,
                        "source_payload": src_row,
                        "target_payload": {},
                        "diff_fields": [
                            {"field": "existence", "source": "Present in Snapshot", "target": "Missing in Target Domain"}
                        ],
                        "children_preview": [],
                        "available_target_codes": available_codes,
                        "proposed_resolution": SyncResolutionChoice.CREATE_IN_TARGET,
                    }
                )
            elif tgt_row is not None and src_row is not None:
                diffs = _compute_diff_fields(src_row, tgt_row, ["name", "direction", "is_active"])
                if diffs:
                    conflicts.append(
                        {
                            "object_type": self.object_type,
                            "object_label": self.object_label,
                            "record_code": code,
                            "parent_record_code": "",
                            "is_mandatory": False,
                            "is_reserved": False,
                            "referenced_by_mandatory": False,
                            "exists_in_target": True,
                            "source_payload": src_row,
                            "target_payload": tgt_row,
                            "diff_fields": diffs,
                            "children_preview": [],
                            "available_target_codes": available_codes,
                            "proposed_resolution": SyncResolutionChoice.USE_SOURCE,
                        }
                    )
                else:
                    clean_count += 1
        return {"clean_count": clean_count, "reserved_count": 0, "conflicts": conflicts}

    def apply_item(self, *, item: SyncConflictItem, domain: Domain, actor) -> dict:
        bu = item.business_unit
        res = item.resolution
        src = item.source_payload or {}
        if res in (SyncResolutionChoice.USE_TARGET, SyncResolutionChoice.CREATE_IN_TARGET):
            obj, _ = PaymentMethod.objects.update_or_create(
                domain=domain,
                code=item.record_code,
                defaults={
                    "name": (src.get("name") or item.record_code)[:150],
                    "direction": src.get("direction", "BOTH"),
                    "is_active": bool(src.get("is_active", True)),
                },
            )
            return {"action": "APPLIED", "code": obj.code}
        if res in (SyncResolutionChoice.CREATE_NEW, SyncResolutionChoice.MAP_TO_EXISTING):
            if res == SyncResolutionChoice.CREATE_NEW:
                new_code = item.new_target_code.strip().upper()
                tpl = item.target_payload or src
                obj, _ = PaymentMethod.objects.get_or_create(
                    domain=domain,
                    code=new_code,
                    defaults={"name": (tpl.get("name") or new_code)[:150], "direction": tpl.get("direction", "BOTH")},
                )
            else:
                obj = PaymentMethod.objects.get(domain=domain, code=item.mapped_target_code.strip().upper())
            if bu:
                bun = BusinessUnitNameConfig.objects.filter(business_unit=bu).first()
                if bun:
                    upd = []
                    if bun.preferred_payment_method_id and bun.preferred_payment_method.code == item.record_code:
                        bun.preferred_payment_method = obj
                        upd.append("preferred_payment_method")
                    if bun.payment_receipt_method_id and bun.payment_receipt_method.code == item.record_code:
                        bun.payment_receipt_method = obj
                        upd.append("payment_receipt_method")
                    if upd:
                        bun.save(update_fields=upd + ["updated_at"])
            return {"action": "REMAPPED", "code": obj.code}
        return {"action": "RETAINED_TARGET" if res == SyncResolutionChoice.USE_SOURCE else "IGNORED", "code": item.record_code}


class AddressRecordSyncAdapter(SyncObjectAdapter):
    object_type = "ADDRESS_RECORD"
    object_label = "Business Unit Addresses"

    def target_codes(self, *, domain: Domain) -> set[str]:
        return set(AddressRecord.objects.filter(domain=domain).values_list("address_code", flat=True))

    def analyze_unit(self, *, bu: BusinessUnit, domain: Domain, source_snapshot: dict) -> dict:
        target_map = {
            a.address_code: {
                "code": a.address_code,
                "description": a.description,
                "city": a.city,
                "country": a.country,
                "email": a.email,
                "is_active": a.is_active,
            }
            for a in AddressRecord.objects.filter(domain=domain).order_by("address_code")
        }
        available_codes = sorted(target_map.keys())
        snap_rows = {
            (r.get("address_code") or r.get("code") or "").strip().upper(): r
            for r in (source_snapshot.get("addresses") or [])
            if isinstance(r, dict) and (r.get("address_code") or r.get("code") or "").strip()
        }
        links = list(BusinessUnitAddressLink.objects.select_related("address").filter(business_unit=bu))
        links_by_code: dict[str, list[dict]] = {}
        for lk in links:
            links_by_code.setdefault(lk.address.address_code, []).append(
                {
                    "type": "AddressLink",
                    "designation": lk.designation,
                    "is_primary": lk.designation == "PRIMARY",
                }
            )
        bun = BusinessUnitNameConfig.objects.select_related("invoice_address").filter(business_unit=bu).first()
        ref_codes = set(links_by_code.keys())
        if bun and bun.invoice_address_id:
            ref_codes.add(bun.invoice_address.address_code)
            links_by_code.setdefault(bun.invoice_address.address_code, []).append(
                {"type": "BUNInvoiceDefault", "bu_code": bu.code}
            )

        all_codes = sorted(ref_codes | set(snap_rows.keys()))
        clean_count = 0
        conflicts = []
        for code in all_codes:
            tgt_row = target_map.get(code)
            src_row = snap_rows.get(code)
            if src_row is None and tgt_row is not None:
                clean_count += 1
                continue
            if src_row is not None:
                src_row = {
                    "code": code,
                    "description": (src_row.get("description") or f"Address {code}").strip(),
                    "city": (src_row.get("city") or "").strip(),
                    "country": (src_row.get("country") or "").strip(),
                    "email": (src_row.get("email") or "").strip(),
                    "is_active": bool(src_row.get("is_active", True)),
                }
            children = links_by_code.get(code, [])
            is_mandatory = any(c.get("is_primary") or c.get("type") == "BUNInvoiceDefault" for c in children)
            if tgt_row is None and src_row is not None:
                conflicts.append(
                    {
                        "object_type": self.object_type,
                        "object_label": self.object_label,
                        "record_code": code,
                        "parent_record_code": "",
                        "is_mandatory": is_mandatory,
                        "is_reserved": False,
                        "referenced_by_mandatory": is_mandatory,
                        "exists_in_target": False,
                        "source_payload": src_row,
                        "target_payload": {},
                        "diff_fields": [
                            {"field": "existence", "source": "Present in Snapshot", "target": "Missing in Target Domain"}
                        ],
                        "children_preview": children,
                        "available_target_codes": available_codes,
                        "proposed_resolution": SyncResolutionChoice.CREATE_IN_TARGET,
                    }
                )
            elif tgt_row is not None and src_row is not None:
                diffs = _compute_diff_fields(src_row, tgt_row, ["description", "city", "country", "email", "is_active"])
                if diffs:
                    conflicts.append(
                        {
                            "object_type": self.object_type,
                            "object_label": self.object_label,
                            "record_code": code,
                            "parent_record_code": "",
                            "is_mandatory": is_mandatory,
                            "is_reserved": False,
                            "referenced_by_mandatory": is_mandatory,
                            "exists_in_target": True,
                            "source_payload": src_row,
                            "target_payload": tgt_row,
                            "diff_fields": diffs,
                            "children_preview": children,
                            "available_target_codes": available_codes,
                            "proposed_resolution": SyncResolutionChoice.USE_SOURCE,
                        }
                    )
                else:
                    clean_count += 1
        return {"clean_count": clean_count, "reserved_count": 0, "conflicts": conflicts}

    def apply_item(self, *, item: SyncConflictItem, domain: Domain, actor) -> dict:
        bu = item.business_unit
        res = item.resolution
        src = item.source_payload or {}
        if res in (SyncResolutionChoice.USE_TARGET, SyncResolutionChoice.CREATE_IN_TARGET):
            obj, _ = AddressRecord.objects.update_or_create(
                domain=domain,
                address_code=item.record_code,
                defaults={
                    "description": (src.get("description") or f"Address {item.record_code}")[:150],
                    "city": (src.get("city") or "")[:100],
                    "country": (src.get("country") or "")[:100],
                    "email": src.get("email", "") or "",
                    "is_active": bool(src.get("is_active", True)),
                },
            )
            return {"action": "APPLIED", "code": obj.address_code}
        if res in (SyncResolutionChoice.CREATE_NEW, SyncResolutionChoice.MAP_TO_EXISTING):
            if res == SyncResolutionChoice.CREATE_NEW:
                new_code = item.new_target_code.strip().upper()
                tpl = item.target_payload or src
                obj, _ = AddressRecord.objects.get_or_create(
                    domain=domain,
                    address_code=new_code,
                    defaults={
                        "description": (tpl.get("description") or f"Address {new_code}")[:150],
                        "city": (tpl.get("city") or "")[:100],
                        "country": (tpl.get("country") or "")[:100],
                        "email": tpl.get("email", "") or "",
                        "is_active": True,
                    },
                )
            else:
                obj = AddressRecord.objects.get(domain=domain, address_code=item.mapped_target_code.strip().upper())
            if bu:
                BusinessUnitAddressLink.objects.filter(
                    business_unit=bu, address__address_code=item.record_code
                ).update(address=obj)
                BusinessUnitNameConfig.objects.filter(
                    business_unit=bu, invoice_address__address_code=item.record_code
                ).update(invoice_address=obj)
            return {"action": "REMAPPED_CHILDREN", "code": obj.address_code}
        return {"action": "RETAINED_TARGET" if res == SyncResolutionChoice.USE_SOURCE else "IGNORED", "code": item.record_code}


class DocumentFormatSyncAdapter(SyncObjectAdapter):
    """
    Document Format ownership & mapping validator (Section 12.4):
    Ensures any BU-specific document format explicitly targets the correct Business Unit.
    """

    object_type = "DOCUMENT_FORMAT"
    object_label = "Document Formats"

    def target_codes(self, *, domain: Domain) -> set[str]:
        codes: set[str] = set()
        for bu in BusinessUnit.objects.filter(domain=domain).only("copy_metadata"):
            for fmt in (bu.copy_metadata or {}).get("document_formats", []) or []:
                if isinstance(fmt, dict) and fmt.get("code"):
                    codes.add(str(fmt["code"]).strip().upper())
        return codes

    def analyze_unit(self, *, bu: BusinessUnit, domain: Domain, source_snapshot: dict) -> dict:
        formats = [
            f
            for f in (source_snapshot.get("document_formats") or [])
            if isinstance(f, dict) and (f.get("code") or "").strip()
        ]
        clean_count = 0
        conflicts = []
        existing_domain_codes = sorted(self.target_codes(domain=domain))
        for fmt in formats:
            code = (fmt.get("code") or "").strip().upper()
            target_bu_code = (fmt.get("target_bu_code") or bu.code).strip().upper()
            src_row = {
                "code": code,
                "name": (fmt.get("name") or code).strip(),
                "target_bu_code": target_bu_code,
            }
            tgt_row = {
                "code": code,
                "name": (fmt.get("name") or code).strip(),
                "target_bu_code": bu.code,
            }
            if target_bu_code != bu.code:
                conflicts.append(
                    {
                        "object_type": self.object_type,
                        "object_label": self.object_label,
                        "record_code": code,
                        "parent_record_code": target_bu_code,
                        "is_mandatory": True,
                        "is_reserved": False,
                        "referenced_by_mandatory": True,
                        "exists_in_target": True,
                        "source_payload": src_row,
                        "target_payload": tgt_row,
                        "diff_fields": [
                            {
                                "field": "target_bu_code",
                                "source": target_bu_code,
                                "target": bu.code,
                            }
                        ],
                        "children_preview": [],
                        "available_target_codes": existing_domain_codes,
                        "proposed_resolution": SyncResolutionChoice.USE_SOURCE,
                    }
                )
            else:
                clean_count += 1
        return {"clean_count": clean_count, "reserved_count": 0, "conflicts": conflicts}

    def validate_item(
        self,
        *,
        item: SyncConflictItem,
        domain: Domain,
        all_items: list[SyncConflictItem],
    ) -> tuple[str, str]:
        if item.resolution == SyncResolutionChoice.USE_TARGET:
            src_bu = (item.source_payload or {}).get("target_bu_code", "")
            if src_bu and src_bu != item.business_unit_code:
                return (
                    SyncObjectResult.FAILED,
                    f"Document format '{item.record_code}' references BU '{src_bu}' instead of target BU '{item.business_unit_code}'. Use Source (retain target BU), Create New, or Map to Existing.",
                )
        return (SyncObjectResult.PASSED, "")

    def apply_item(self, *, item: SyncConflictItem, domain: Domain, actor) -> dict:
        bu = item.business_unit
        if bu is None:
            return {"action": "NO_OP", "code": item.record_code}
        meta = dict(bu.copy_metadata or {})
        formats = list(meta.get("document_formats") or [])
        target_code = (
            item.new_target_code.strip().upper()
            if item.resolution == SyncResolutionChoice.CREATE_NEW
            else (
                item.mapped_target_code.strip().upper()
                if item.resolution == SyncResolutionChoice.MAP_TO_EXISTING
                else item.record_code
            )
        )
        updated = False
        for fmt in formats:
            if isinstance(fmt, dict) and (fmt.get("code") or "").strip().upper() == item.record_code:
                fmt["code"] = target_code
                fmt["target_bu_code"] = bu.code
                updated = True
        if not updated:
            formats.append({"code": target_code, "name": (item.target_payload or {}).get("name", target_code), "target_bu_code": bu.code})
        meta["document_formats"] = formats
        bu.copy_metadata = meta
        bu.save(update_fields=["copy_metadata", "updated_at"])
        return {"action": "ALIGNED_DOCUMENT_FORMAT", "code": target_code}


SYNC_OBJECT_ADAPTERS: list[SyncObjectAdapter] = [
    CurrencyCodeSyncAdapter(),
    FinancialCalendarSyncAdapter(),
    DataAccessGroupSyncAdapter(),
    AccountReferenceSyncAdapter(),
    PaymentTermsGroupSyncAdapter(),
    PaymentMethodSyncAdapter(),
    AddressRecordSyncAdapter(),
    DocumentFormatSyncAdapter(),
]

_ADAPTER_BY_TYPE: dict[str, SyncObjectAdapter] = {a.object_type: a for a in SYNC_OBJECT_ADAPTERS}


def register_sync_adapter(adapter: SyncObjectAdapter) -> None:
    """Allow future ERP modules to register additional reference-data synchronization adapters."""
    if adapter.object_type not in _ADAPTER_BY_TYPE:
        SYNC_OBJECT_ADAPTERS.append(adapter)
    _ADAPTER_BY_TYPE[adapter.object_type] = adapter


# ── Core Validation & Summary Calculation ────────────────────────────────────


def _validate_single_conflict_item(
    *,
    item: SyncConflictItem,
    domain: Domain,
    all_items: list[SyncConflictItem],
    target_codes_cache: dict[str, set[str]],
) -> tuple[str, str]:
    res = item.resolution
    if res == SyncResolutionChoice.UNRESOLVED:
        return (SyncObjectResult.VERIFICATION_REQUIRED, "Resolution required.")

    if item.is_reserved and res in (SyncResolutionChoice.USE_TARGET, SyncResolutionChoice.IGNORE):
        return (SyncObjectResult.FAILED, f"Reserved system record '{item.record_code}' cannot be overwritten or ignored.")

    if res == SyncResolutionChoice.IGNORE:
        if item.is_mandatory or item.referenced_by_mandatory:
            return (
                SyncObjectResult.FAILED,
                f"Mandatory or referenced record '{item.record_code}' cannot be assigned Ignore.",
            )
        return (SyncObjectResult.RESOLVED, "Optional unreferenced item excluded.")

    if res == SyncResolutionChoice.CREATE_IN_TARGET:
        if item.exists_in_target or item.record_code in target_codes_cache.get(item.object_type, set()):
            return (
                SyncObjectResult.FAILED,
                f"Record '{item.record_code}' already exists in target environment; CREATE_IN_TARGET is invalid.",
            )
        return (SyncObjectResult.RESOLVED, "Validated for creation in Target.")

    if res == SyncResolutionChoice.MAP_TO_EXISTING:
        mapped = (item.mapped_target_code or "").strip().upper()
        valid_targets = target_codes_cache.get(item.object_type, set()) | set(item.available_target_codes or [])
        if not mapped or mapped not in valid_targets:
            return (
                SyncObjectResult.FAILED,
                f"Map to Existing requires a valid existing target code (got '{mapped or 'empty'}').",
            )
        return (SyncObjectResult.RESOLVED, f"Mapped to existing target '{mapped}'.")

    if res == SyncResolutionChoice.CREATE_NEW:
        new_code = (item.new_target_code or "").strip().upper()
        if not new_code:
            return (SyncObjectResult.FAILED, "Create New requires a non-empty new target code.")
        if new_code in target_codes_cache.get(item.object_type, set()):
            return (
                SyncObjectResult.FAILED,
                f"New code '{new_code}' already exists in Target Domain.",
            )
        # Detect conflicting CREATE_NEW assignments within the same job & object type
        clashes = [
            other
            for other in all_items
            if other.id != item.id
            and other.object_type == item.object_type
            and other.resolution == SyncResolutionChoice.CREATE_NEW
            and (other.new_target_code or "").strip().upper() == new_code
            and other.record_code != item.record_code
        ]
        if clashes:
            return (
                SyncObjectResult.FAILED,
                f"Conflicting Create New mapping: '{new_code}' is assigned to multiple distinct source records.",
            )
        return (SyncObjectResult.RESOLVED, f"Validated Create New as '{new_code}'.")

    adapter = _ADAPTER_BY_TYPE.get(item.object_type)
    if adapter is not None:
        adapter_res, adapter_msg = adapter.validate_item(item=item, domain=domain, all_items=all_items)
        if adapter_res == SyncObjectResult.FAILED:
            return (SyncObjectResult.FAILED, adapter_msg)

    if res in (SyncResolutionChoice.USE_TARGET, SyncResolutionChoice.USE_SOURCE):
        if not item.exists_in_target and item.record_code not in target_codes_cache.get(item.object_type, set()):
            return (
                SyncObjectResult.FAILED,
                f"Record '{item.record_code}' does not exist in target environment; use Create in Target, Map to Existing, or Create New.",
            )
        return (SyncObjectResult.RESOLVED, f"Validated ({item.get_resolution_display()}).")

    return (SyncObjectResult.FAILED, "Unsupported resolution option.")


def _recompute_sync_summaries(sync_job: SyncJob) -> dict:
    """
    Recalculate all 10 `SyncObjectSummary` numeric columns and overall job status from persisted items.
    Never accepts manual counts.
    """
    items = list(sync_job.conflict_items.all().order_by("object_type", "business_unit_code", "record_code"))
    base_totals = (sync_job.validation_summary_json or {}).get("adapter_totals", {})
    by_type: dict[str, list[SyncConflictItem]] = {}
    for it in items:
        by_type.setdefault(it.object_type, []).append(it)

    summaries = list(sync_job.object_summaries.all())
    any_failed = False
    total_unresolved = 0
    total_conflicts = len(items)

    for summary in summaries:
        obj_items = by_type.get(summary.object_type, [])
        base_meta = base_totals.get(summary.object_type, {})
        clean_cnt = int(base_meta.get("clean_count", 0))
        base_reserved = int(base_meta.get("reserved_count", 0))

        ignored = sum(1 for i in obj_items if i.resolution == SyncResolutionChoice.IGNORE)
        created_src = sum(1 for i in obj_items if i.resolution == SyncResolutionChoice.CREATE_IN_TARGET)
        map_exist = sum(1 for i in obj_items if i.resolution == SyncResolutionChoice.MAP_TO_EXISTING)
        create_new = sum(1 for i in obj_items if i.resolution == SyncResolutionChoice.CREATE_NEW)
        use_source = sum(1 for i in obj_items if i.resolution == SyncResolutionChoice.USE_SOURCE)
        use_target = sum(1 for i in obj_items if i.resolution == SyncResolutionChoice.USE_TARGET)
        unresolved = sum(1 for i in obj_items if i.resolution == SyncResolutionChoice.UNRESOLVED)
        failed_cnt = sum(1 for i in obj_items if i.validation_result == SyncObjectResult.FAILED)
        reserved = max(base_reserved, sum(1 for i in obj_items if i.is_reserved))

        summary.total_count = clean_cnt + len(obj_items)
        summary.reserved_count = reserved
        summary.ignored_count = ignored
        summary.created_using_source_count = created_src
        summary.map_to_existing_count = map_exist
        summary.mapped_to_new_name_count = create_new
        summary.target_used_count = use_source
        summary.target_overwritten_count = use_target
        summary.target_refreshed_count = clean_cnt
        summary.unresolved_count = unresolved

        if failed_cnt > 0:
            summary.validation_result = SyncObjectResult.FAILED
            summary.validation_notes = f"{failed_cnt} record(s) failed validation rules."
            any_failed = True
        elif unresolved > 0:
            summary.validation_result = SyncObjectResult.VERIFICATION_REQUIRED
            summary.validation_notes = f"{unresolved} record(s) require conflict resolution."
        elif len(obj_items) > 0:
            summary.validation_result = SyncObjectResult.RESOLVED
            summary.validation_notes = f"All {len(obj_items)} difference(s) resolved."
        else:
            summary.validation_result = SyncObjectResult.PASSED
            summary.validation_notes = "No discrepancies detected."
        summary.save()
        total_unresolved += unresolved

    # Update per-unit breakdown for Group sync visibility (Section 10.1)
    unit_breakdown = []
    for entry in (sync_job.unit_results_json or []):
        bu_code = entry.get("code")
        bu_items = [i for i in items if i.business_unit_code == bu_code]
        bu_unres = sum(1 for i in bu_items if i.resolution == SyncResolutionChoice.UNRESOLVED)
        bu_fail = sum(1 for i in bu_items if i.validation_result == SyncObjectResult.FAILED)
        unit_breakdown.append(
            {
                **entry,
                "conflict_count": len(bu_items),
                "unresolved_count": bu_unres,
                "failed_count": bu_fail,
                "ready": (bu_unres == 0 and bu_fail == 0),
            }
        )
    if unit_breakdown:
        sync_job.unit_results_json = unit_breakdown

    return {
        "any_failed": any_failed,
        "total_unresolved": total_unresolved,
        "total_conflicts": total_conflicts,
    }


# ── Public Synchronization Service Functions ─────────────────────────────────


@transaction.atomic
def analyze_synchronization(
    *,
    entity_type: str,
    entity_id: str,
    target_mode: str = SyncTargetMode.DOMAIN,
    actor,
    comment: str = "",
    request=None,
) -> SyncJob:
    """
    Start Synchronization analysis for a Business Unit or Business Unit Group:
    compares BU/Snapshot master data against Target Domain, calculates `SyncObjectSummary`
    metrics, generates `SyncConflictItem` diffs, and transitions `SyncJob` to `READY_FOR_VALIDATION`.
    """
    etype = (entity_type or "").strip().upper()
    if etype not in ("BUSINESS_UNIT", "GROUP"):
        raise ValidationError({"entity_type": "Synchronization supports BUSINESS_UNIT or GROUP."})

    if etype == "BUSINESS_UNIT":
        bu = BusinessUnit.objects.select_related("domain", "domain__organization", "group").filter(id=entity_id).first()
        if bu is None:
            raise ValidationError({"entity_id": "Business unit not found."})
        _ensure_domain_admin_access(actor, bu.domain)
        domain = bu.domain
        group = bu.group
        units = [bu]
        code_snap = bu.code
        name_snap = bu.name
    else:
        group = BusinessUnitGroup.objects.select_related("domain", "domain__organization").filter(id=entity_id).first()
        if group is None:
            raise ValidationError({"entity_id": "Business unit group not found."})
        _ensure_domain_admin_access(actor, group.domain)
        domain = group.domain
        bu = None
        units = list(
            scope_business_units_for_user(actor, domain=domain)
            .filter(group=group)
            .select_related("group", "data_access_group")
            .order_by("code")
        )
        code_snap = group.code
        name_snap = group.name

    if not units:
        raise ValidationError({"entity_id": "No business units found in the selected group to synchronize."})

    effective_mode = (
        SyncTargetMode.PACKED_SNAPSHOT
        if (target_mode == SyncTargetMode.PACKED_SNAPSHOT or group.group_type == GroupType.PACKED_STORE)
        else SyncTargetMode.DOMAIN
    )

    locks = _acquire_sync_locks(domain=domain, units=units, actor=actor, comment=comment)
    try:
        now = timezone.now()
        op_job = BUAOperationJob.objects.create(
            operation_type=OperationJobType.SYNC,
            organization=domain.organization,
            domain=domain,
            group=group,
            business_unit=bu,
            entity_type_snapshot=etype,
            entity_code_snapshot=code_snap,
            entity_name_snapshot=name_snap,
            status=OperationJobStatus.RUNNING,
            stage="Analyzing reference differences",
            progress_percent=25,
            comment=comment[:255] or f"Analyze synchronization for {code_snap}",
            requested_by=actor,
            started_at=now,
        )

        sync_job = SyncJob.objects.create(
            operation_job=op_job,
            domain=domain,
            source_group=group,
            source_bu=bu,
            entity_type=etype,
            target_mode=effective_mode,
            sync_status=SyncStatus.SYNCHRONIZATION_REQUIRED,
            is_group_batch=(etype == "GROUP"),
            created_by=actor,
        )

        adapter_totals: dict[str, dict] = {
            a.object_type: {"clean_count": 0, "reserved_count": 0, "label": a.object_label}
            for a in SYNC_OBJECT_ADAPTERS
        }
        unit_results = []
        created_conflicts: list[SyncConflictItem] = []

        for unit in units:
            snap = _source_snapshot_for_unit(bu=unit, domain=domain, target_mode=effective_mode)
            unit_conflicts = 0
            for adapter in SYNC_OBJECT_ADAPTERS:
                res = adapter.analyze_unit(bu=unit, domain=domain, source_snapshot=snap)
                adapter_totals[adapter.object_type]["clean_count"] += int(res.get("clean_count", 0))
                adapter_totals[adapter.object_type]["reserved_count"] += int(res.get("reserved_count", 0))
                for c in res.get("conflicts", []):
                    unit_conflicts += 1
                    created_conflicts.append(
                        SyncConflictItem(
                            sync_job=sync_job,
                            business_unit=unit,
                            business_unit_code=unit.code,
                            object_type=c["object_type"],
                            object_label=c["object_label"],
                            record_code=c["record_code"],
                            parent_record_code=c.get("parent_record_code", ""),
                            is_mandatory=bool(c.get("is_mandatory", False)),
                            is_reserved=bool(c.get("is_reserved", False)),
                            referenced_by_mandatory=bool(c.get("referenced_by_mandatory", False)),
                            exists_in_target=bool(c.get("exists_in_target", False)),
                            source_payload=c.get("source_payload", {}),
                            target_payload=c.get("target_payload", {}),
                            diff_fields=c.get("diff_fields", []),
                            children_preview=c.get("children_preview", []),
                            available_target_codes=c.get("available_target_codes", []),
                            proposed_resolution=c.get("proposed_resolution", SyncResolutionChoice.UNRESOLVED),
                            resolution=SyncResolutionChoice.UNRESOLVED,
                            validation_result=SyncObjectResult.VERIFICATION_REQUIRED,
                            validation_message="Pending object validation.",
                        )
                    )
            unit_results.append(
                {
                    "id": str(unit.id),
                    "code": unit.code,
                    "name": unit.name,
                    "sync_required": unit.sync_required,
                    "conflict_count": unit_conflicts,
                    "unresolved_count": unit_conflicts,
                    "failed_count": 0,
                    "ready": unit_conflicts == 0,
                }
            )

        if created_conflicts:
            SyncConflictItem.objects.bulk_create(created_conflicts)

        for adapter in SYNC_OBJECT_ADAPTERS:
            SyncObjectSummary.objects.create(
                sync_job=sync_job,
                object_type=adapter.object_type,
                object_label=adapter.object_label,
            )

        sync_job.unit_results_json = unit_results
        sync_job.validation_summary_json = {"adapter_totals": adapter_totals}
        stats = _recompute_sync_summaries(sync_job)

        sync_job.sync_status = SyncStatus.READY_FOR_VALIDATION
        sync_job.save()

        op_job.status = OperationJobStatus.READY
        op_job.stage = "Ready for Validation"
        op_job.progress_percent = 50
        op_job.records_total = sum(s.total_count for s in sync_job.object_summaries.all())
        op_job.records_processed = op_job.records_total
        op_job.result_summary_json = {
            "sync_job_id": str(sync_job.id),
            "sync_status": sync_job.sync_status,
            "conflicts": stats["total_conflicts"],
            "unresolved": stats["total_unresolved"],
        }
        op_job.save()

        record_bua_audit(
            entity_type=AuditEntityType.SYNCHRONIZATION,
            entity_id=str(sync_job.id),
            entity_code=code_snap,
            action_code="SYNC_ANALYZE",
            action_description=(
                f"Analyzed synchronization for {etype.lower().replace('_', ' ')} '{code_snap}': "
                f"{stats['total_conflicts']} discrepancy item(s) identified"
            ),
            operator=actor,
            domain=domain,
            new_values={
                "sync_job_id": str(sync_job.id),
                "target_mode": effective_mode,
                "sync_status": sync_job.sync_status,
                "conflicts": stats["total_conflicts"],
            },
            comment=comment or f"Analyzed sync for {code_snap}",
            request=request,
            group_code_snapshot=group.code if group else "",
            operation_job_id=op_job.id,
        )
        return sync_job
    finally:
        _release_sync_locks(locks)


@transaction.atomic
def validate_sync_job(*, sync_job: SyncJob, actor, comment: str = "", request=None) -> SyncJob:
    """
    Validate all `SyncConflictItem`s and object rules (Section 11.1):
    sets `sync_status` to `FAILED_VALIDATION` when any validation error occurs,
    or `READY_FOR_SYNCHRONIZATION` when all objects pass structural validation.
    """
    locked_job = (
        SyncJob.objects.select_for_update(of=("self",))
        .select_related("domain", "operation_job", "source_group", "source_bu")
        .get(pk=sync_job.pk)
    )
    _ensure_domain_admin_access(actor, locked_job.domain)
    if locked_job.sync_status == SyncStatus.COMPLETED:
        return locked_job

    locked_job.sync_status = SyncStatus.VALIDATION_IN_PROGRESS
    locked_job.save(update_fields=["sync_status", "updated_at"])

    items = list(locked_job.conflict_items.select_for_update().all())
    target_codes_cache = {
        a.object_type: a.target_codes(domain=locked_job.domain) for a in SYNC_OBJECT_ADAPTERS
    }

    now = timezone.now()
    for item in items:
        val_res, val_msg = _validate_single_conflict_item(
            item=item,
            domain=locked_job.domain,
            all_items=items,
            target_codes_cache=target_codes_cache,
        )
        item.validation_result = val_res
        item.validation_message = val_msg[:255]
        item.save(update_fields=["validation_result", "validation_message"])

    stats = _recompute_sync_summaries(locked_job)
    if stats["any_failed"]:
        locked_job.sync_status = SyncStatus.FAILED_VALIDATION
        locked_job.operation_job.status = OperationJobStatus.FAILED
        locked_job.operation_job.stage = "Failed Validation"
        locked_job.operation_job.error_details = "One or more objects failed synchronization validation."
    else:
        locked_job.sync_status = SyncStatus.READY_FOR_SYNCHRONIZATION
        locked_job.operation_job.status = OperationJobStatus.READY
        locked_job.operation_job.stage = (
            "Ready to Execute Synchronization"
            if stats["total_unresolved"] == 0
            else f"Validated ({stats['total_unresolved']} item(s) awaiting resolution)"
        )
        locked_job.operation_job.error_details = ""

    locked_job.operation_job.progress_percent = 70 if not stats["any_failed"] else 55
    locked_job.operation_job.result_summary_json = {
        "sync_job_id": str(locked_job.id),
        "sync_status": locked_job.sync_status,
        "unresolved": stats["total_unresolved"],
        "any_failed": stats["any_failed"],
    }
    locked_job.operation_job.save()

    val_summary = dict(locked_job.validation_summary_json or {})
    val_summary["last_validated_at"] = now.isoformat()
    val_summary["any_failed"] = stats["any_failed"]
    val_summary["total_unresolved"] = stats["total_unresolved"]
    locked_job.validation_summary_json = val_summary
    locked_job.save()

    code_snap = locked_job.source_bu.code if locked_job.source_bu_id else (locked_job.source_group.code if locked_job.source_group_id else locked_job.domain.code)
    record_bua_audit(
        entity_type=AuditEntityType.SYNCHRONIZATION,
        entity_id=str(locked_job.id),
        entity_code=code_snap,
        action_code="SYNC_VALIDATE",
        action_description=f"Validated sync job for '{code_snap}' -> {locked_job.sync_status}",
        operator=actor,
        domain=locked_job.domain,
        new_values={
            "sync_status": locked_job.sync_status,
            "any_failed": stats["any_failed"],
            "unresolved": stats["total_unresolved"],
        },
        comment=comment or f"Validation result: {locked_job.sync_status}",
        request=request,
        operation_job_id=locked_job.operation_job_id,
    )
    return locked_job


@transaction.atomic
def resolve_sync_conflict_item(
    *,
    sync_job: SyncJob,
    item_id: str,
    resolution: str,
    mapped_target_code: str = "",
    new_target_code: str = "",
    actor,
    comment: str = "",
    request=None,
) -> tuple[SyncConflictItem, SyncJob]:
    """Validate and apply an administrator's resolution choice on a single conflict item."""
    locked_job = SyncJob.objects.select_for_update().select_related("domain", "operation_job").get(pk=sync_job.pk)
    _ensure_domain_admin_access(actor, locked_job.domain)
    if locked_job.sync_status == SyncStatus.COMPLETED:
        raise ValidationError("Completed synchronization jobs cannot be modified.")

    item = locked_job.conflict_items.select_for_update().filter(id=item_id).first()
    if item is None:
        raise ValidationError({"item_id": "Conflict item not found in this synchronization job."})

    if resolution not in SyncResolutionChoice.values:
        raise ValidationError({"resolution": "Unsupported resolution choice."})

    prev_state = {
        "resolution": item.resolution,
        "mapped_target_code": item.mapped_target_code,
        "new_target_code": item.new_target_code,
    }

    item.resolution = resolution
    item.mapped_target_code = (mapped_target_code or "").strip().upper()
    item.new_target_code = (new_target_code or "").strip().upper()
    all_items = list(locked_job.conflict_items.all())
    target_codes_cache = {
        a.object_type: a.target_codes(domain=locked_job.domain) for a in SYNC_OBJECT_ADAPTERS
    }
    val_res, val_msg = _validate_single_conflict_item(
        item=item,
        domain=locked_job.domain,
        all_items=all_items,
        target_codes_cache=target_codes_cache,
    )
    if val_res == SyncObjectResult.FAILED:
        raise ValidationError({"resolution": val_msg})

    now = timezone.now()
    item.validation_result = val_res
    item.validation_message = val_msg[:255]
    item.resolved_by = actor
    item.resolved_at = now if resolution != SyncResolutionChoice.UNRESOLVED else None
    item.save()

    stats = _recompute_sync_summaries(locked_job)
    if stats["any_failed"]:
        locked_job.sync_status = SyncStatus.FAILED_VALIDATION
    elif locked_job.sync_status == SyncStatus.FAILED_VALIDATION:
        locked_job.sync_status = SyncStatus.READY_FOR_VALIDATION
    locked_job.save(update_fields=["unit_results_json", "sync_status", "updated_at"])

    record_bua_audit(
        entity_type=AuditEntityType.SYNCHRONIZATION,
        entity_id=str(locked_job.id),
        entity_code=item.record_code,
        action_code="SYNC_RESOLVE_ITEM",
        action_description=f"Set resolution '{item.resolution}' on {item.object_type}:{item.record_code}",
        operator=actor,
        domain=locked_job.domain,
        previous_values=prev_state,
        new_values={
            "resolution": item.resolution,
            "mapped_target_code": item.mapped_target_code,
            "new_target_code": item.new_target_code,
        },
        comment=comment or f"Resolved {item.record_code} using {item.resolution}",
        request=request,
        operation_job_id=locked_job.operation_job_id,
    )
    return item, locked_job


@transaction.atomic
def bulk_resolve_sync_conflicts(
    *,
    sync_job: SyncJob,
    item_ids: list[str] | None = None,
    filters: dict | None = None,
    resolution: str,
    mapped_target_code: str = "",
    dry_run: bool = False,
    actor,
    comment: str = "",
    request=None,
) -> dict:
    """Preview or apply a resolution across filtered or explicitly selected conflict items."""
    locked_job = SyncJob.objects.select_for_update().select_related("domain", "operation_job").get(pk=sync_job.pk)
    _ensure_domain_admin_access(actor, locked_job.domain)
    if locked_job.sync_status == SyncStatus.COMPLETED:
        raise ValidationError("Completed synchronization jobs cannot be modified.")
    if resolution not in SyncResolutionChoice.values:
        raise ValidationError({"resolution": "Unsupported resolution choice."})
    if resolution == SyncResolutionChoice.CREATE_NEW:
        raise ValidationError({"resolution": "Create New requires unique target codes per item and cannot be bulk-assigned."})

    qs = locked_job.conflict_items.select_for_update().all()
    if item_ids:
        qs = qs.filter(id__in=item_ids)
    if filters:
        if filters.get("object_type") and filters["object_type"] != "ALL":
            qs = qs.filter(object_type=filters["object_type"])
        if filters.get("is_mandatory") in (True, False, "true", "false"):
            val = filters["is_mandatory"] in (True, "true")
            qs = qs.filter(is_mandatory=val)
        if filters.get("resolution") and filters["resolution"] != "ALL":
            qs = qs.filter(resolution=filters["resolution"])
        if filters.get("validation_result") and filters["validation_result"] != "ALL":
            qs = qs.filter(validation_result=filters["validation_result"])

    selected = list(qs)
    if not selected:
        raise ValidationError("No matching conflict items selected for bulk resolution.")

    all_items = list(locked_job.conflict_items.all())
    target_codes_cache = {
        a.object_type: a.target_codes(domain=locked_job.domain) for a in SYNC_OBJECT_ADAPTERS
    }
    now = timezone.now()
    preview_rows = []
    eligible = []
    rejected = []

    for item in selected:
        candidate = SyncConflictItem(
            id=item.id,
            sync_job=item.sync_job,
            business_unit=item.business_unit,
            business_unit_code=item.business_unit_code,
            object_type=item.object_type,
            object_label=item.object_label,
            record_code=item.record_code,
            is_mandatory=item.is_mandatory,
            is_reserved=item.is_reserved,
            referenced_by_mandatory=item.referenced_by_mandatory,
            exists_in_target=item.exists_in_target,
            source_payload=item.source_payload,
            target_payload=item.target_payload,
            available_target_codes=item.available_target_codes,
            resolution=resolution,
            mapped_target_code=(mapped_target_code or "").strip().upper(),
        )
        val_res, val_msg = _validate_single_conflict_item(
            item=candidate,
            domain=locked_job.domain,
            all_items=all_items,
            target_codes_cache=target_codes_cache,
        )
        entry = {
            "id": str(item.id),
            "object_type": item.object_type,
            "business_unit_code": item.business_unit_code,
            "record_code": item.record_code,
            "eligible": val_res != SyncObjectResult.FAILED,
            "validation_result": val_res,
            "validation_message": val_msg,
        }
        preview_rows.append(entry)
        if val_res == SyncObjectResult.FAILED:
            rejected.append(entry)
        else:
            eligible.append((item, val_res, val_msg))

    if dry_run:
        return {
            "dry_run": True,
            "total_matched": len(selected),
            "eligible_count": len(eligible),
            "rejected_count": len(rejected),
            "items": preview_rows,
        }

    if rejected:
        raise ValidationError(
            {
                "bulk_resolve": f"{len(rejected)} selected item(s) failed validation for '{resolution}' (e.g. {rejected[0]['record_code']}: {rejected[0]['validation_message']})."
            }
        )

    for item, val_res, val_msg in eligible:
        item.resolution = resolution
        item.mapped_target_code = (mapped_target_code or "").strip().upper()
        item.validation_result = val_res
        item.validation_message = val_msg[:255]
        item.resolved_by = actor
        item.resolved_at = now if resolution != SyncResolutionChoice.UNRESOLVED else None
        item.save()

    stats = _recompute_sync_summaries(locked_job)
    if not stats["any_failed"] and locked_job.sync_status == SyncStatus.FAILED_VALIDATION:
        locked_job.sync_status = SyncStatus.READY_FOR_VALIDATION
        locked_job.save(update_fields=["sync_status", "updated_at"])

    record_bua_audit(
        entity_type=AuditEntityType.SYNCHRONIZATION,
        entity_id=str(locked_job.id),
        entity_code=locked_job.source_bu.code if locked_job.source_bu_id else (locked_job.source_group.code if locked_job.source_group_id else locked_job.domain.code),
        action_code="SYNC_BULK_RESOLVE",
        action_description=f"Bulk-resolved {len(eligible)} sync item(s) using {resolution}",
        operator=actor,
        domain=locked_job.domain,
        new_values={"resolution": resolution, "updated_count": len(eligible)},
        comment=comment or f"Bulk resolution ({resolution}) on {len(eligible)} item(s)",
        request=request,
        operation_job_id=locked_job.operation_job_id,
    )
    return {
        "dry_run": False,
        "total_matched": len(selected),
        "eligible_count": len(eligible),
        "rejected_count": 0,
        "items": preview_rows,
    }


def execute_sync_job(
    *,
    sync_job: SyncJob,
    preview_only: bool = False,
    actor,
    comment: str = "",
    request=None,
) -> dict:
    """
    Execute final synchronization (Section 12.5):
      - `preview_only=True`: runs final validation + returns safe execution plan without mutating target data.
      - `preview_only=False`: acquires exclusive SYNCHRONIZE lock, re-validates, applies resolved actions inside
        an atomic transaction (rolling back completely on failure), clears `sync_required` only on truly
        synchronized BUs (and groups only when all contained BUs are clean), and records durable audit logs.
    """
    job_pre = SyncJob.objects.select_related("domain", "operation_job", "source_group", "source_bu").get(pk=sync_job.pk)
    _ensure_domain_admin_access(actor, job_pre.domain)

    # Idempotency guard
    if job_pre.sync_status == SyncStatus.COMPLETED and not preview_only:
        return {
            "idempotent_replay": True,
            "sync_status": job_pre.sync_status,
            "completion_report": job_pre.completion_report_json,
        }

    # Final validation before preview or execution
    validated = validate_sync_job(sync_job=job_pre, actor=actor, comment=comment, request=request)
    items = list(validated.conflict_items.select_related("business_unit").all())
    unresolved = [i for i in items if i.resolution == SyncResolutionChoice.UNRESOLVED]
    failed = [i for i in items if i.validation_result == SyncObjectResult.FAILED]

    plan_actions = [
        {
            "id": str(i.id),
            "object_type": i.object_type,
            "business_unit_code": i.business_unit_code,
            "record_code": i.record_code,
            "resolution": i.resolution,
            "mapped_target_code": i.mapped_target_code,
            "new_target_code": i.new_target_code,
        }
        for i in items
    ]

    if preview_only:
        return {
            "preview_only": True,
            "sync_status": validated.sync_status,
            "can_execute": len(unresolved) == 0 and len(failed) == 0,
            "unresolved_count": len(unresolved),
            "failed_count": len(failed),
            "planned_actions": plan_actions,
        }

    if failed:
        raise ValidationError(
            {"sync": f"Cannot execute synchronization while {len(failed)} item(s) fail validation."}
        )
    if unresolved:
        raise ConflictError(
            f"Resolve all {len(unresolved)} remaining Unresolved conflict item(s) before final synchronization."
        )

    domain = validated.domain
    if validated.is_group_batch and validated.source_group_id:
        units = list(
            BusinessUnit.objects.filter(group=validated.source_group)
            .select_related("group")
            .order_by("code")
        )
    elif validated.source_bu_id:
        units = [validated.source_bu]
    else:
        units = []

    locks = _acquire_sync_locks(domain=domain, units=units, actor=actor, comment=comment)
    try:
        try:
            with transaction.atomic():
                locked_job = (
                    SyncJob.objects.select_for_update(of=("self",))
                    .select_related("domain", "operation_job", "source_group", "source_bu")
                    .get(pk=validated.pk)
                )
                locked_job.sync_status = SyncStatus.SYNCHRONIZING
                locked_job.save(update_fields=["sync_status", "updated_at"])

                applied_outcomes = []
                now = timezone.now()
                for item in (
                    locked_job.conflict_items.select_for_update(of=("self",))
                    .select_related("business_unit")
                    .order_by("object_type", "record_code")
                ):
                    if item.applied_at is not None:
                        continue
                    adapter = _ADAPTER_BY_TYPE.get(item.object_type)
                    if adapter is None:
                        raise RuntimeError(f"No sync adapter registered for '{item.object_type}'.")
                    outcome = adapter.apply_item(item=item, domain=domain, actor=actor)
                    item.applied_at = now
                    item.save(update_fields=["applied_at"])
                    applied_outcomes.append(
                        {
                            "object_type": item.object_type,
                            "record_code": item.record_code,
                            "business_unit_code": item.business_unit_code,
                            "resolution": item.resolution,
                            **outcome,
                        }
                    )

                unit_completion = []
                for unit in units:
                    locked_bu = BusinessUnit.objects.select_for_update().get(pk=unit.pk)
                    remaining_unres = locked_job.conflict_items.filter(
                        business_unit=locked_bu,
                        resolution=SyncResolutionChoice.UNRESOLVED,
                    ).count()
                    if remaining_unres == 0:
                        locked_bu.sync_required = False
                        locked_bu.sync_reason = ""
                        locked_bu.last_action_code = "SYNCHRONIZE"
                        locked_bu.last_action_at = now
                        locked_bu.last_action_comment = (
                            comment.strip() or f"Synchronized against {locked_job.get_target_mode_display()}"
                        )[:255]
                        locked_bu.save(
                            update_fields=[
                                "sync_required",
                                "sync_reason",
                                "last_action_code",
                                "last_action_at",
                                "last_action_comment",
                                "updated_at",
                            ]
                        )
                    unit_completion.append(
                        {
                            "id": str(locked_bu.id),
                            "code": locked_bu.code,
                            "name": locked_bu.name,
                            "synchronized": remaining_unres == 0,
                            "sync_required": locked_bu.sync_required,
                        }
                    )

                # Group-level sync_required clears ONLY if EVERY unit in the group is now in sync (Section 10.1)
                if locked_job.source_group_id:
                    locked_group = BusinessUnitGroup.objects.select_for_update().get(pk=locked_job.source_group_id)
                    unsynced_in_group = BusinessUnit.objects.filter(group=locked_group, sync_required=True).count()
                    if unsynced_in_group == 0:
                        locked_group.sync_required = False
                        locked_group.sync_reason = ""
                        locked_group.last_action_code = "SYNCHRONIZE"
                        locked_group.last_action_at = now
                        locked_group.last_action_comment = (
                            comment.strip() or f"Group synchronized ({len(units)} unit(s))"
                        )[:255]
                        locked_group.save(
                            update_fields=[
                                "sync_required",
                                "sync_reason",
                                "last_action_code",
                                "last_action_at",
                                "last_action_comment",
                                "updated_at",
                            ]
                        )

                report = {
                    "sync_job_id": str(locked_job.id),
                    "completed_at": now.isoformat(),
                    "target_mode": locked_job.target_mode,
                    "units_synchronized": unit_completion,
                    "actions_applied_count": len(applied_outcomes),
                    "applied_actions": applied_outcomes,
                }
                locked_job.sync_status = SyncStatus.COMPLETED
                locked_job.completed_at = now
                locked_job.unit_results_json = unit_completion
                locked_job.completion_report_json = report
                locked_job.save()

                op_job = locked_job.operation_job
                op_job.status = OperationJobStatus.COMPLETED
                op_job.stage = "Synchronization Completed"
                op_job.progress_percent = 100
                op_job.records_succeeded = len(applied_outcomes)
                op_job.completed_at = now
                op_job.result_summary_json = report
                op_job.save()

                code_snap = (
                    locked_job.source_bu.code
                    if locked_job.source_bu_id
                    else (locked_job.source_group.code if locked_job.source_group_id else domain.code)
                )
                record_bua_audit(
                    entity_type=AuditEntityType.SYNCHRONIZATION,
                    entity_id=str(locked_job.id),
                    entity_code=code_snap,
                    action_code="SYNCHRONIZE",
                    action_description=(
                        f"Completed synchronization for '{code_snap}': "
                        f"{len(applied_outcomes)} change(s) applied across {len(unit_completion)} unit(s)"
                    ),
                    operator=actor,
                    domain=domain,
                    new_values=report,
                    comment=comment or f"Synchronized {code_snap}",
                    request=request,
                    central_event=AuditEvent.BUA_SYNCHRONIZED,
                    group_code_snapshot=locked_job.source_group.code if locked_job.source_group_id else "",
                    post_action_status="COMPLETED",
                    operation_job_id=op_job.id,
                )

                return {
                    "idempotent_replay": False,
                    "sync_status": locked_job.sync_status,
                    "completion_report": report,
                }
        except Exception as exc:
            # Atomic block rolled back all reference-data changes cleanly; persist failure state
            with transaction.atomic():
                failed_job = SyncJob.objects.select_for_update().select_related("operation_job").get(pk=validated.pk)
                failed_job.sync_status = SyncStatus.FAILED_SYNCHRONIZATION
                failed_job.save(update_fields=["sync_status", "updated_at"])
                op_job = failed_job.operation_job
                op_job.status = OperationJobStatus.FAILED
                op_job.stage = "Failed Synchronization"
                op_job.error_details = str(exc)
                op_job.completed_at = timezone.now()
                op_job.save(update_fields=["status", "stage", "error_details", "completed_at"])
                record_bua_audit(
                    entity_type=AuditEntityType.SYNCHRONIZATION,
                    entity_id=str(failed_job.id),
                    entity_code=failed_job.source_bu.code if failed_job.source_bu_id else (failed_job.source_group.code if failed_job.source_group_id else domain.code),
                    action_code="SYNC_FAILED",
                    action_description=f"Synchronization failed cleanly without partial writes: {exc}",
                    operator=actor,
                    domain=domain,
                    comment=comment or str(exc)[:250],
                    request=request,
                    operation_job_id=op_job.id,
                )
            raise ValidationError({"sync": f"Synchronization failed and was safely rolled back: {exc}"})
    finally:
        _release_sync_locks(locks)
