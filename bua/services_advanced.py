"""
bua/services_advanced.py

Phase 6 Extension (Stage 7) — Advanced Business Unit Administration Services:
  1. Referential Integrity Check + IntegrityIssue investigation & IntegrityCheckAdapter registry
  2. Enable Trusted Constraints (PostgreSQL VALIDATE CONSTRAINT + safe fallback reporting)
  3. Clear Work Tables (WorkTableCleanupAdapter registry, retention policies, dry-run preview & execution)
  4. Housekeeping (HousekeepingAdapter registry, non-destructive session/lock/job sweeps)
  5. Amend Base Language (Domain base language switch + propagation preview & audit)
  6. Update Base Language Descriptions (LocalizationText standard refresh vs custom preservation)
  7. Recreate Missing Foreign Keys (strictly Domain or single-BU scope; Group explicitly blocked)
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from datetime import timedelta

from django.apps import apps
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone

from audit.models import AuditEvent

from .models import (
    AccountReference,
    ArchiveDesignation,
    AuditEntityType,
    BUAAuditLog,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitConfig,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    BusinessUnitOperationLock,
    ConnectionStatus,
    CurrencyCode,
    Domain,
    FinancialCalendar,
    GroupType,
    IntegrityIssue,
    IntegrityIssueSeverity,
    LocalizationObjectType,
    LocalizationText,
    OperationJobStatus,
    OperationJobType,
    OperationLockType,
    OperatorPreference,
    OperatorSession,
    SyncConflictItem,
    SyncJob,
    SyncObjectSummary,
    SyncStatus,
    WorkTableCleanupPolicy,
)
from .permissions import user_capability_map
from .services import (
    ConflictError,
    _ensure_domain_admin_access,
    get_or_create_bu_config,
    get_session_idle_timeout_seconds,
    record_bua_audit,
    sweep_stale_sessions,
)
from .services_access import sweep_expired_operation_locks


# ── Supported Language Catalog & Seed Descriptions ───────────────────────────

LANGUAGE_CODE_REGEX = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?$")

SUPPORTED_LANGUAGES: list[dict[str, str]] = [
    {"code": "en-GB", "description": "English (United Kingdom)"},
    {"code": "en-US", "description": "English (United States)"},
    {"code": "fr-FR", "description": "French (France)"},
    {"code": "de-DE", "description": "German (Germany)"},
    {"code": "es-ES", "description": "Spanish (Spain)"},
    {"code": "pt-PT", "description": "Portuguese (Portugal)"},
    {"code": "sw-KE", "description": "Swahili (Kenya)"},
    {"code": "ar-AE", "description": "Arabic (UAE)"},
]

BASE_CATALOG_ITEMS: list[tuple[str, str, dict[str, str]]] = [
    (
        LocalizationObjectType.SYSTEM_DESCRIPTION,
        "BUA_TITLE",
        {
            "en-GB": "Business Unit Administration",
            "en-US": "Business Unit Administration",
            "fr-FR": "Administration des unités d'entreprise",
            "de-DE": "Geschäftseinheiten-Verwaltung",
            "es-ES": "Administración de unidades de negocio",
            "pt-PT": "Administração de unidades de negócio",
            "sw-KE": "Usimamizi wa Vitengo vya Biashara",
            "ar-AE": "إدارة وحدات الأعمال",
        },
    ),
    (
        LocalizationObjectType.SYSTEM_DESCRIPTION,
        "LEDGER_ACCOUNT_CODE",
        {
            "en-GB": "Chart of Accounts Code",
            "en-US": "Chart of Accounts Code",
            "fr-FR": "Code du plan comptable",
            "de-DE": "Kontenplan-Code",
            "es-ES": "Código del plan de cuentas",
            "pt-PT": "Código do plano de contas",
            "sw-KE": "Msimbo wa Orodha ya Akaunti",
            "ar-AE": "رمز دليل الحسابات",
        },
    ),
    (
        LocalizationObjectType.FILTER,
        "FLT_ACTIVE_LIVE_BU",
        {
            "en-GB": "Active Live Business Units",
            "en-US": "Active Live Business Units",
            "fr-FR": "Unités actives en production",
            "de-DE": "Aktive produktive Geschäftseinheiten",
            "es-ES": "Unidades de negocio activas",
            "pt-PT": "Unidades de negócio ativas",
            "sw-KE": "Vitengo vya Biashara Vilivyo Hai",
            "ar-AE": "وحدات الأعمال النشطة",
        },
    ),
    (
        LocalizationObjectType.DOCUMENT_FORMAT,
        "DOC_STD_JOURNAL",
        {
            "en-GB": "Standard Ledger Journal Listing",
            "en-US": "Standard Ledger Journal Listing",
            "fr-FR": "Liste standard des écritures",
            "de-DE": "Standard-Buchungsjournal",
            "es-ES": "Listado estándar de asientos",
            "pt-PT": "Listagem padrão de lançamentos",
            "sw-KE": "Orodha ya Kawaida ya Majalada",
            "ar-AE": "كشف قيود اليومية القياسي",
        },
    ),
    (
        LocalizationObjectType.DOCUMENT_FORMAT,
        "DOC_TAX_INVOICE",
        {
            "en-GB": "Standard Sales Invoice Layout",
            "en-US": "Standard Sales Invoice Layout",
            "fr-FR": "Modèle standard de facture de vente",
            "de-DE": "Standard-Ausgangsrechnungsformular",
            "es-ES": "Formato estándar de factura de venta",
            "pt-PT": "Modelo padrão de fatura de venda",
            "sw-KE": "Mpangilio wa Kawaida wa Ankara",
            "ar-AE": "نموذج فاتورة المبيعات القياسي",
        },
    ),
    (
        LocalizationObjectType.ROLE,
        "ROLE_FINANCE_ADMIN",
        {
            "en-GB": "Financial Systems Administrator",
            "en-US": "Financial Systems Administrator",
            "fr-FR": "Administrateur des systèmes financiers",
            "de-DE": "Administrator für Finanzsysteme",
            "es-ES": "Administrador de sistemas financieros",
            "pt-PT": "Administrador de sistemas financeiros",
            "sw-KE": "Msimamizi wa Mifumo ya Fedha",
            "ar-AE": "مسؤول الأنظمة المالية",
        },
    ),
    (
        LocalizationObjectType.ROLE,
        "ROLE_LEDGER_AUDITOR",
        {
            "en-GB": "Read-Only Audit Reviewer",
            "en-US": "Read-Only Audit Reviewer",
            "fr-FR": "Réviseur d'audit en lecture seule",
            "de-DE": "Schreibgeschützter Prüfungsrevisor",
            "es-ES": "Revisor de auditoría de solo lectura",
            "pt-PT": "Revisor de auditoria só de leitura",
            "sw-KE": "Mkaguzi wa Hesabu wa Kusoma Tu",
            "ar-AE": "مراجع تدقيق للقراءة فقط",
        },
    ),
]


def _require_capability(actor, cap_name: str, domain: Domain):
    _ensure_domain_admin_access(actor, domain)
    caps = user_capability_map(actor)
    if not caps.get(cap_name):
        raise PermissionDenied(f"You do not have '{cap_name}' permission for this operation.")


def _resolve_scope(
    *,
    domain: Domain,
    scope_type: str = "DOMAIN",
    group: BusinessUnitGroup | None = None,
    business_unit: BusinessUnit | None = None,
    allow_group: bool = True,
) -> tuple[str, BusinessUnitGroup | None, BusinessUnit | None]:
    normalized = (scope_type or "DOMAIN").strip().upper()
    if normalized not in {"DOMAIN", "GROUP", "BUSINESS_UNIT"}:
        raise ValidationError({"scope_type": "Scope type must be DOMAIN, GROUP, or BUSINESS_UNIT."})
    if normalized == "GROUP":
        if not allow_group:
            raise ValidationError(
                {"scope_type": "Recreate Missing Foreign Keys is only permitted at Domain or single Business Unit scope (not Group)."}
            )
        if group is None:
            raise ValidationError({"group_id": "A Business Unit Group is required when scope_type is GROUP."})
        if group.domain_id != domain.id:
            raise ValidationError({"group_id": "Selected group does not belong to this Domain."})
        return "GROUP", group, None
    if normalized == "BUSINESS_UNIT":
        if business_unit is None:
            raise ValidationError({"business_unit_id": "A Business Unit is required when scope_type is BUSINESS_UNIT."})
        if business_unit.domain_id != domain.id:
            raise ValidationError({"business_unit_id": "Selected business unit does not belong to this Domain."})
        return "BUSINESS_UNIT", business_unit.group, business_unit
    return "DOMAIN", None, None


def _acquire_bu_or_group_lock(
    *,
    domain: Domain,
    scope_type: str,
    group: BusinessUnitGroup | None,
    business_unit: BusinessUnit | None,
    operation_type: str,
    actor,
    notes: str,
    sweep_expired: bool = True,
) -> BusinessUnitOperationLock | None:
    if sweep_expired:
        sweep_expired_operation_locks(domain=domain)
    now = timezone.now()
    expires = now + timedelta(minutes=15)
    try:
        if scope_type == "BUSINESS_UNIT" and business_unit is not None:
            return BusinessUnitOperationLock.objects.create(
                domain=domain,
                business_unit=business_unit,
                operation_type=operation_type,
                locked_by=actor,
                expires_at=expires,
                notes=notes[:255],
                is_active=True,
            )
        if scope_type == "GROUP" and group is not None:
            if BusinessUnitOperationLock.objects.filter(
                domain=domain, business_unit__group=group, is_active=True
            ).exists():
                raise ConflictError(f"One or more business units in '{group.code}' already hold an active operation lock.")
            return BusinessUnitOperationLock.objects.create(
                domain=domain,
                group=group,
                operation_type=operation_type,
                locked_by=actor,
                expires_at=expires,
                notes=notes[:255],
                is_active=True,
            )
        active_domain_locks = BusinessUnitOperationLock.objects.filter(domain=domain, is_active=True)
        if not sweep_expired:
            active_domain_locks = active_domain_locks.filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        if active_domain_locks.exists():
            raise ConflictError("Another exclusive administrative lock is currently active in this Domain.")
        return None
    except IntegrityError:
        raise ConflictError("Another exclusive operation lock is currently active for the selected target.")


def _release_lock(lock: BusinessUnitOperationLock | None):
    if lock is not None:
        lock.is_active = False
        lock.released_at = timezone.now()
        lock.save(update_fields=["is_active", "released_at"])


def _snapshot_fields(scope_type: str, domain: Domain, group: BusinessUnitGroup | None, bu: BusinessUnit | None) -> tuple[str, str]:
    if scope_type == "BUSINESS_UNIT" and bu is not None:
        return bu.code, bu.name
    if scope_type == "GROUP" and group is not None:
        return group.code, group.name
    return domain.code, domain.name


# ── 1. Referential Integrity Check & Extensible Registry ─────────────────────


class IntegrityCheckAdapter(ABC):
    """Contract for ERP modules to register referential integrity scanners."""

    module_key: str = ""
    module_label: str = ""

    def is_implemented(self) -> bool:
        return False

    @abstractmethod
    def scan(
        self,
        *,
        domain: Domain,
        scope_type: str,
        group: BusinessUnitGroup | None,
        business_unit: BusinessUnit | None,
    ) -> list[dict]:
        """Return list of issue dicts matching IntegrityIssue fields."""


class _PendingFutureIntegrityAdapter(IntegrityCheckAdapter):
    def __init__(self, module_key: str, module_label: str):
        self.module_key = module_key
        self.module_label = module_label

    def is_implemented(self) -> bool:
        return False

    def scan(self, *, domain, scope_type, group, business_unit) -> list[dict]:
        return []


INTEGRITY_CHECK_ADAPTERS: dict[str, IntegrityCheckAdapter] = {}


def register_integrity_adapter(adapter: IntegrityCheckAdapter) -> None:
    INTEGRITY_CHECK_ADAPTERS[adapter.module_key] = adapter


def reset_default_integrity_adapters() -> None:
    INTEGRITY_CHECK_ADAPTERS.clear()
    defaults = [
        _PendingFutureIntegrityAdapter("GL_LEDGER", "General Ledger & Journals (Pending Phase 7)"),
        _PendingFutureIntegrityAdapter("ORDER_FULFILMENT", "Order Fulfilment & Inventory (Pending Future Module)"),
    ]
    for ad in defaults:
        INTEGRITY_CHECK_ADAPTERS[ad.module_key] = ad


reset_default_integrity_adapters()


def _scan_bua_referential_integrity(
    *,
    domain: Domain,
    scope_type: str,
    group: BusinessUnitGroup | None,
    business_unit: BusinessUnit | None,
) -> tuple[list[dict], int]:
    """Inspect real BUA configuration, pairing, account, address, operator, and DB FK consistency."""
    issues: list[dict] = []
    checks_executed = 0

    bu_qs = BusinessUnit.objects.filter(domain=domain).select_related("group", "domain")
    if scope_type == "GROUP" and group is not None:
        bu_qs = bu_qs.filter(group=group)
    elif scope_type == "BUSINESS_UNIT" and business_unit is not None:
        bu_qs = bu_qs.filter(pk=business_unit.pk)

    scoped_bus = list(bu_qs)
    active_currency_codes = set(
        CurrencyCode.objects.filter(domain=domain, is_active=True).values_list("code", flat=True)
    )
    domain_accounts_by_id = {
        a.account_code: a for a in AccountReference.objects.filter(domain=domain, business_unit__isnull=True)
    }

    for bu in scoped_bus:
        checks_executed += 1
        # A. Group/Domain & Live Flag consistency
        if bu.group.domain_id != bu.domain_id:
            issues.append(
                {
                    "entity_type": "BUSINESS_UNIT",
                    "entity_code": bu.code,
                    "table_or_object": "bua_businessunit",
                    "record_identifier": str(bu.id),
                    "expected_relationship": f"group.domain_id == {bu.domain_id}",
                    "actual_relationship": f"group.domain_id == {bu.group.domain_id}",
                    "description": f"Business Unit '{bu.code}' belongs to a group outside its Domain.",
                    "severity": IntegrityIssueSeverity.ERROR,
                    "recommended_correction": "Move or reassign the Business Unit cleanly inside the same Domain.",
                }
            )
        expected_live = bu.group.group_type == GroupType.LIVE
        if bu.is_live_environment != expected_live:
            issues.append(
                {
                    "entity_type": "BUSINESS_UNIT",
                    "entity_code": bu.code,
                    "table_or_object": "bua_businessunit.is_live_environment",
                    "record_identifier": str(bu.id),
                    "expected_relationship": f"is_live_environment == {expected_live}",
                    "actual_relationship": f"is_live_environment == {bu.is_live_environment}",
                    "description": f"Business Unit '{bu.code}' live environment flag disagrees with parent group type '{bu.group.group_type}'.",
                    "severity": IntegrityIssueSeverity.ERROR,
                    "recommended_correction": "Resave the Business Unit or convert the Store group cleanly to align environment flags.",
                }
            )

        # B. BusinessUnitConfig reference checks
        cfg = get_or_create_bu_config(bu)
        checks_executed += 1
        for field_label, ccy_code in (
            ("Value 1 (Base Currency)", cfg.v1_currency_code),
            ("Value 3 Currency", cfg.v3_currency_code),
            ("Value 4 Currency", cfg.v4_currency_code if cfg.v4_enabled else ""),
            ("Value 5 Currency", cfg.v5_currency_code if cfg.v5_enabled else ""),
        ):
            code_clean = (ccy_code or "").strip().upper()
            if code_clean and code_clean not in active_currency_codes:
                issues.append(
                    {
                        "entity_type": "BUSINESS_UNIT",
                        "entity_code": bu.code,
                        "table_or_object": "bua_businessunitconfig -> bua_currencycode",
                        "record_identifier": str(cfg.id),
                        "expected_relationship": f"Active CurrencyCode('{code_clean}') in Domain {domain.code}",
                        "actual_relationship": f"CurrencyCode('{code_clean}') missing or inactive",
                        "description": f"{field_label} on BU '{bu.code}' references inactive/missing currency '{code_clean}'.",
                        "severity": IntegrityIssueSeverity.ERROR,
                        "recommended_correction": f"Create/activate Currency Code '{code_clean}' in Domain reference data or run Synchronization.",
                    }
                )

        if cfg.financial_calendar_id and cfg.financial_calendar.domain_id != domain.id:
            issues.append(
                {
                    "entity_type": "BUSINESS_UNIT",
                    "entity_code": bu.code,
                    "table_or_object": "bua_businessunitconfig -> bua_financialcalendar",
                    "record_identifier": str(cfg.id),
                    "expected_relationship": f"calendar.domain_id == {domain.id}",
                    "actual_relationship": f"calendar.domain_id == {cfg.financial_calendar.domain_id}",
                    "description": f"Financial Calendar on BU '{bu.code}' belongs to another Domain.",
                    "severity": IntegrityIssueSeverity.ERROR,
                    "recommended_correction": "Assign an active Financial Calendar belonging to this Domain.",
                }
            )

        # C. Balancing accounts & Memo account checks
        bu_accounts = {
            **domain_accounts_by_id,
            **{a.account_code: a for a in AccountReference.objects.filter(domain=domain, business_unit=bu)},
        }
        for bal_field, acct_code in (
            ("v1_credit_account_code", cfg.v1_credit_account_code),
            ("v1_debit_account_code", cfg.v1_debit_account_code),
            ("v2_credit_account_code", cfg.v2_credit_account_code),
            ("v2_debit_account_code", cfg.v2_debit_account_code),
            ("v3_credit_account_code", cfg.v3_credit_account_code),
            ("v3_debit_account_code", cfg.v3_debit_account_code),
            ("v4_credit_account_code", cfg.v4_credit_account_code),
            ("v4_debit_account_code", cfg.v4_debit_account_code),
        ):
            ac = (acct_code or "").strip().upper()
            if not ac:
                continue
            ref = bu_accounts.get(ac)
            if ref is None:
                issues.append(
                    {
                        "entity_type": "BUSINESS_UNIT",
                        "entity_code": bu.code,
                        "table_or_object": f"bua_businessunitconfig.{bal_field}",
                        "record_identifier": str(cfg.id),
                        "expected_relationship": f"AccountReference('{ac}') active in {bu.code}/Domain",
                        "actual_relationship": "AccountReference record missing",
                        "description": f"Balancing account '{ac}' ({bal_field}) on BU '{bu.code}' does not exist.",
                        "severity": IntegrityIssueSeverity.ERROR,
                        "recommended_correction": f"Register AccountReference '{ac}' via Domain/BU Setup or Synchronization.",
                    }
                )
            elif not ref.is_active or ref.is_memo:
                issues.append(
                    {
                        "entity_type": "BUSINESS_UNIT",
                        "entity_code": bu.code,
                        "table_or_object": f"bua_businessunitconfig.{bal_field}",
                        "record_identifier": str(cfg.id),
                        "expected_relationship": "Active Non-Memo financial balancing account",
                        "actual_relationship": (
                            f"Account '{ac}' has is_memo=True" if ref.is_memo else f"Account '{ac}' is inactive"
                        ),
                        "description": f"Balancing account '{ac}' ({bal_field}) on BU '{bu.code}' is a Memo or inactive account.",
                        "severity": IntegrityIssueSeverity.ERROR,
                        "recommended_correction": "Select an active non-Memo balancing account in Business Unit Setup.",
                    }
                )

        # D. Archive 1:1 pairing consistency
        checks_executed += 1
        if cfg.archive_to_bu_id:
            target = cfg.archive_to_bu
            if target.domain_id != bu.domain_id:
                issues.append(
                    {
                        "entity_type": "BUSINESS_UNIT",
                        "entity_code": bu.code,
                        "table_or_object": "bua_businessunitconfig.archive_to_bu",
                        "record_identifier": str(cfg.id),
                        "expected_relationship": f"archive_to_bu.domain_id == {bu.domain_id}",
                        "actual_relationship": f"archive_to_bu.domain_id == {target.domain_id}",
                        "description": f"Archive target '{target.code}' for BU '{bu.code}' crosses Domain boundaries.",
                        "severity": IntegrityIssueSeverity.ERROR,
                        "recommended_correction": "Clear invalid cross-domain archive pairing.",
                    }
                )
            if target.archive_designation != ArchiveDesignation.ARCHIVE:
                issues.append(
                    {
                        "entity_type": "BUSINESS_UNIT",
                        "entity_code": bu.code,
                        "table_or_object": "bua_businessunitconfig.archive_to_bu",
                        "record_identifier": str(cfg.id),
                        "expected_relationship": f"Target '{target.code}' archive_designation == ARCHIVE",
                        "actual_relationship": f"Target '{target.code}' archive_designation == {target.archive_designation}",
                        "description": f"Archive destination '{target.code}' linked from '{bu.code}' is not designated as an Archive BU.",
                        "severity": IntegrityIssueSeverity.WARNING,
                        "recommended_correction": f"Set archive_designation of '{target.code}' to Archive Business Unit.",
                    }
                )

        # E. BusinessUnitNameConfig & Address Links consistency
        bun = BusinessUnitNameConfig.objects.filter(business_unit=bu).select_related(
            "payment_terms_group", "invoice_address", "preferred_payment_method", "payment_receipt_method"
        ).first()
        if bun is not None:
            checks_executed += 1
            if bun.invoice_address_id and bun.invoice_address.domain_id != domain.id:
                issues.append(
                    {
                        "entity_type": "BUSINESS_UNIT",
                        "entity_code": bu.code,
                        "table_or_object": "bua_businessunitnameconfig -> bua_addressrecord",
                        "record_identifier": str(bun.id),
                        "expected_relationship": f"invoice_address.domain_id == {domain.id}",
                        "actual_relationship": f"invoice_address.domain_id == {bun.invoice_address.domain_id}",
                        "description": f"Invoice address on BUN '{bu.code}' references an external Domain.",
                        "severity": IntegrityIssueSeverity.ERROR,
                        "recommended_correction": "Reassign Invoice Address to a valid AddressRecord in this Domain.",
                    }
                )

        for link in BusinessUnitAddressLink.objects.filter(business_unit=bu).select_related("address"):
            checks_executed += 1
            if link.address.domain_id != domain.id:
                issues.append(
                    {
                        "entity_type": "BUSINESS_UNIT",
                        "entity_code": bu.code,
                        "table_or_object": "bua_businessunitaddresslink -> bua_addressrecord",
                        "record_identifier": str(link.id),
                        "expected_relationship": f"address.domain_id == {domain.id}",
                        "actual_relationship": f"address.domain_id == {link.address.domain_id}",
                        "description": f"Address link ({link.designation}) on BU '{bu.code}' points outside Domain.",
                        "severity": IntegrityIssueSeverity.ERROR,
                        "recommended_correction": "Update Business Unit Address Setup to use a Domain-owned address.",
                    }
                )

        # F. Sync State Consistency
        failed_sync = SyncJob.objects.filter(
            source_bu=bu,
            sync_status__in=[SyncStatus.FAILED_VALIDATION, SyncStatus.FAILED_SYNCHRONIZATION],
        ).exists()
        if failed_sync and not bu.sync_required:
            issues.append(
                {
                    "entity_type": "BUSINESS_UNIT",
                    "entity_code": bu.code,
                    "table_or_object": "bua_syncjob -> bua_businessunit",
                    "record_identifier": str(bu.id),
                    "expected_relationship": "sync_required == True when failed SyncJob remains unresolved",
                    "actual_relationship": "sync_required == False",
                    "description": f"BU '{bu.code}' has unresolved failed synchronization jobs while marked In Sync.",
                    "severity": IntegrityIssueSeverity.WARNING,
                    "recommended_correction": "Run Business Unit Synchronization to verify or resolve pending items.",
                }
            )

    # G. Domain-level OperatorPreference cross-org checks (when scope_type == DOMAIN)
    if scope_type == "DOMAIN":
        checks_executed += 1
        bad_prefs = OperatorPreference.objects.filter(default_business_unit__isnull=False).select_related(
            "user", "default_business_unit", "default_business_unit__domain"
        )
        for pref in bad_prefs:
            if pref.default_business_unit.domain_id == domain.id and getattr(pref.user, "organization_id", None) != domain.organization_id:
                issues.append(
                    {
                        "entity_type": "DOMAIN",
                        "entity_code": domain.code,
                        "table_or_object": "bua_operatorpreference",
                        "record_identifier": str(pref.id),
                        "expected_relationship": f"user.organization_id == {domain.organization_id}",
                        "actual_relationship": f"user.organization_id == {getattr(pref.user, 'organization_id', None)}",
                        "description": f"User '{pref.user.email}' has cross-organization default BU preference.",
                        "severity": IntegrityIssueSeverity.ERROR,
                        "recommended_correction": "Reset operator default Business Unit preference.",
                    }
                )

    # H. PostgreSQL DB-level unvalidated constraints or SQLite FK check
    checks_executed += 1
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT c.conrelid::regclass::text, c.conname, c.contype
                FROM pg_constraint c
                JOIN pg_class t ON t.oid = c.conrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                WHERE n.nspname = current_schema()
                  AND t.relname LIKE 'bua_%'
                  AND c.convalidated = FALSE
                ORDER BY t.relname, c.conname
                """
            )
            for tbl, conname, contype in cursor.fetchall():
                issues.append(
                    {
                        "entity_type": "DOMAIN",
                        "entity_code": domain.code,
                        "table_or_object": str(tbl),
                        "record_identifier": str(conname),
                        "expected_relationship": "convalidated == True (Trusted Constraint)",
                        "actual_relationship": f"convalidated == False (type={contype})",
                        "description": f"PostgreSQL constraint '{conname}' on '{tbl}' is untrusted (NOT VALID).",
                        "severity": IntegrityIssueSeverity.WARNING,
                        "recommended_correction": "Run Enable Trusted Constraints in Advanced Administration.",
                    }
                )

    return issues, checks_executed


def run_referential_integrity_check(
    *,
    domain: Domain,
    scope_type: str = "DOMAIN",
    group: BusinessUnitGroup | None = None,
    business_unit: BusinessUnit | None = None,
    auto_flag_sync: bool = False,
    comment: str = "",
    actor,
    request=None,
) -> dict:
    """Execute Referential Integrity validation across BUA + registered adapters and persist IntegrityIssue records."""
    _require_capability(actor, "can_check_referential_integrity", domain)
    norm_scope, scoped_grp, scoped_bu = _resolve_scope(
        domain=domain, scope_type=scope_type, group=group, business_unit=business_unit, allow_group=True
    )
    lock = _acquire_bu_or_group_lock(
        domain=domain,
        scope_type=norm_scope,
        group=scoped_grp,
        business_unit=scoped_bu,
        operation_type=OperationLockType.INTEGRITY_CHECK,
        actor=actor,
        notes=f"Referential Integrity Check ({norm_scope})",
    )
    now = timezone.now()
    entity_code, entity_name = _snapshot_fields(norm_scope, domain, scoped_grp, scoped_bu)

    try:
        all_issues, checks_executed = _scan_bua_referential_integrity(
            domain=domain,
            scope_type=norm_scope,
            group=scoped_grp,
            business_unit=scoped_bu,
        )
        adapter_statuses = []
        for ad in INTEGRITY_CHECK_ADAPTERS.values():
            if ad.is_implemented():
                ad_issues = ad.scan(domain=domain, scope_type=norm_scope, group=scoped_grp, business_unit=scoped_bu)
                all_issues.extend(ad_issues)
                adapter_statuses.append({"module_key": ad.module_key, "module_label": ad.module_label, "implemented": True, "issues": len(ad_issues)})
            else:
                adapter_statuses.append({"module_key": ad.module_key, "module_label": ad.module_label, "implemented": False, "issues": 0})

        error_count = sum(1 for i in all_issues if i["severity"] == IntegrityIssueSeverity.ERROR)
        warning_count = sum(1 for i in all_issues if i["severity"] == IntegrityIssueSeverity.WARNING)
        job_status = OperationJobStatus.COMPLETED_WITH_ERRORS if error_count > 0 else OperationJobStatus.COMPLETED

        with transaction.atomic():
            flagged_units: list[str] = []
            if auto_flag_sync and error_count > 0:
                error_bu_codes = {i["entity_code"] for i in all_issues if i["severity"] == IntegrityIssueSeverity.ERROR and i["entity_type"] == "BUSINESS_UNIT"}
                for bu_obj in BusinessUnit.objects.filter(domain=domain, code__in=error_bu_codes, is_live_environment=True):
                    if not bu_obj.sync_required:
                        bu_obj.sync_required = True
                        bu_obj.sync_reason = "Referential integrity check detected reference errors."
                        bu_obj.save(update_fields=["sync_required", "sync_reason", "updated_at"])
                        flagged_units.append(bu_obj.code)

            op_job = BUAOperationJob.objects.create(
                operation_type=OperationJobType.INTEGRITY_CHECK,
                organization=domain.organization,
                domain=domain,
                group=scoped_grp,
                business_unit=scoped_bu,
                entity_type_snapshot=norm_scope,
                entity_code_snapshot=entity_code,
                entity_name_snapshot=entity_name,
                status=job_status,
                stage="Referential Integrity Scan Complete",
                progress_percent=100,
                records_total=checks_executed,
                records_processed=checks_executed,
                records_succeeded=max(0, checks_executed - len(all_issues)),
                records_failed=error_count,
                warnings_json=[f"{warning_count} warning(s) reported."] if warning_count else [],
                result_summary_json={
                    "scope_type": norm_scope,
                    "checks_executed": checks_executed,
                    "error_count": error_count,
                    "warning_count": warning_count,
                    "total_issues": len(all_issues),
                    "flagged_sync_units": flagged_units,
                    "adapters": adapter_statuses,
                },
                comment=(comment or f"Referential integrity check ({norm_scope})")[:255],
                requested_by=actor,
                started_at=now,
                completed_at=timezone.now(),
            )

            if all_issues:
                IntegrityIssue.objects.bulk_create(
                    [
                        IntegrityIssue(
                            operation_job=op_job,
                            domain=domain,
                            entity_type=item["entity_type"],
                            entity_code=item["entity_code"],
                            table_or_object=item["table_or_object"],
                            record_identifier=item["record_identifier"],
                            expected_relationship=item["expected_relationship"],
                            actual_relationship=item["actual_relationship"],
                            description=item["description"],
                            severity=item["severity"],
                            recommended_correction=item["recommended_correction"],
                        )
                        for item in all_issues
                    ]
                )

            record_bua_audit(
                entity_type=AuditEntityType.MAINTENANCE,
                entity_id=str(op_job.id),
                entity_code=entity_code,
                action_code="INTEGRITY_CHECK",
                action_description=(
                    f"Referential integrity check on {norm_scope} '{entity_code}': "
                    f"{error_count} error(s), {warning_count} warning(s)."
                ),
                operator=actor,
                domain=domain,
                new_values=op_job.result_summary_json,
                comment=op_job.comment,
                request=request,
                central_event=AuditEvent.BUA_ADVANCED_ADMIN,
                post_action_status=job_status,
                operation_job_id=op_job.id,
            )

        return {
            "job_id": str(op_job.id),
            "status": op_job.status,
            "scope_type": norm_scope,
            "entity_code": entity_code,
            "checks_executed": checks_executed,
            "error_count": error_count,
            "warning_count": warning_count,
            "total_issues": len(all_issues),
            "flagged_sync_units": op_job.result_summary_json["flagged_sync_units"],
            "adapters": adapter_statuses,
        }
    finally:
        _release_lock(lock)


def get_integrity_issues_for_job(*, job_id, domain: Domain, severity: str = "") -> dict:
    job = BUAOperationJob.objects.filter(id=job_id, domain=domain).first()
    if job is None:
        raise ValidationError({"job_id": "Operation job not found in this Domain."})
    qs = IntegrityIssue.objects.filter(operation_job=job)
    if severity in (IntegrityIssueSeverity.ERROR, IntegrityIssueSeverity.WARNING):
        qs = qs.filter(severity=severity)
    issues = [
        {
            "id": str(iss.id),
            "entity_type": iss.entity_type,
            "entity_code": iss.entity_code,
            "table_or_object": iss.table_or_object,
            "record_identifier": iss.record_identifier,
            "expected_relationship": iss.expected_relationship,
            "actual_relationship": iss.actual_relationship,
            "description": iss.description,
            "severity": iss.severity,
            "recommended_correction": iss.recommended_correction,
            "is_resolved": iss.is_resolved,
            "created_at": iss.created_at.isoformat(),
        }
        for iss in qs
    ]
    return {
        "job_id": str(job.id),
        "operation_type": job.operation_type,
        "status": job.status,
        "summary": job.result_summary_json,
        "issues": issues,
    }


# ── 2. Enable Trusted Constraints ────────────────────────────────────────────


def _inspect_db_constraints() -> dict:
    """Inspect real database constraints on BUA tables safely (PostgreSQL catalog or SQLite PRAGMA)."""
    constraints: list[dict] = []
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT t.relname, c.conname, c.contype, c.convalidated, pg_get_constraintdef(c.oid, true)
                FROM pg_constraint c
                JOIN pg_class t ON t.oid = c.conrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                WHERE n.nspname = current_schema()
                  AND t.relname LIKE 'bua_%'
                  AND c.contype IN ('f', 'c')
                ORDER BY t.relname, c.conname
                """
            )
            for table_name, conname, contype, convalidated, definition in cursor.fetchall():
                constraints.append(
                    {
                        "table_name": str(table_name),
                        "constraint_name": str(conname),
                        "constraint_type": "FOREIGN_KEY" if contype == "f" else "CHECK",
                        "is_trusted": bool(convalidated),
                        "definition": str(definition),
                    }
                )
    else:
        bua_models = [m for m in apps.get_app_config("bua").get_models()]
        with connection.cursor() as cursor:
            for model in bua_models:
                table = model._meta.db_table
                quoted = connection.ops.quote_name(table)
                cursor.execute(f"PRAGMA foreign_key_list({quoted})")
                for row in cursor.fetchall():
                    constraints.append(
                        {
                            "table_name": table,
                            "constraint_name": f"fk_{table}_{row[3]}",
                            "constraint_type": "FOREIGN_KEY",
                            "is_trusted": True,
                            "definition": f"FOREIGN KEY ({row[3]}) REFERENCES {row[2]}({row[4]})",
                        }
                    )
    untrusted = [c for c in constraints if not c["is_trusted"]]
    return {
        "database_vendor": connection.vendor,
        "total_constraints": len(constraints),
        "trusted_count": len(constraints) - len(untrusted),
        "untrusted_count": len(untrusted),
        "constraints": constraints[:200],
        "untrusted": untrusted,
    }


def enable_trusted_constraints(
    *,
    domain: Domain,
    comment: str = "",
    actor,
    request=None,
) -> dict:
    """Validate any untrusted PostgreSQL NOT VALID constraints on BUA tables and log job & failures."""
    _require_capability(actor, "can_enable_trusted_constraints", domain)
    lock = _acquire_bu_or_group_lock(
        domain=domain,
        scope_type="DOMAIN",
        group=None,
        business_unit=None,
        operation_type=OperationLockType.CONSTRAINTS,
        actor=actor,
        notes="Enable Trusted Constraints",
    )
    now = timezone.now()
    try:
        before = _inspect_db_constraints()
        validated_names: list[str] = []
        failed_items: list[dict] = []

        if connection.vendor == "postgresql":
            # Only act on verified catalog pairs from pg_constraint above (allowlisted exact table + constraint)
            for item in before["untrusted"]:
                tbl = item["table_name"]
                con = item["constraint_name"]
                qtbl = connection.ops.quote_name(tbl)
                qcon = connection.ops.quote_name(con)
                try:
                    with transaction.atomic():
                        with connection.cursor() as cursor:
                            cursor.execute(f"ALTER TABLE {qtbl} VALIDATE CONSTRAINT {qcon}")
                    validated_names.append(f"{tbl}.{con}")
                except DatabaseError as exc:
                    failed_items.append(
                        {
                            "table_or_object": tbl,
                            "record_identifier": con,
                            "expected_relationship": f"Valid trusted constraint {con}",
                            "actual_relationship": "Violated by existing data rows",
                            "description": f"Constraint validation failed on {tbl}.{con}: {exc}",
                            "recommended_correction": "Run Referential Integrity Check and correct violating rows before revalidating.",
                        }
                    )

        after = _inspect_db_constraints()
        job_status = OperationJobStatus.COMPLETED_WITH_ERRORS if failed_items else OperationJobStatus.COMPLETED

        with transaction.atomic():
            op_job = BUAOperationJob.objects.create(
                operation_type=OperationJobType.ENABLE_CONSTRAINTS,
                organization=domain.organization,
                domain=domain,
                entity_type_snapshot="DOMAIN",
                entity_code_snapshot=domain.code,
                entity_name_snapshot=domain.name,
                status=job_status,
                stage="Trusted Constraint Validation Complete",
                progress_percent=100,
                records_total=after["total_constraints"],
                records_processed=after["total_constraints"],
                records_succeeded=len(validated_names) + after["trusted_count"],
                records_failed=len(failed_items),
                result_summary_json={
                    "database_vendor": after["database_vendor"],
                    "total_constraints": after["total_constraints"],
                    "trusted_count": after["trusted_count"],
                    "untrusted_remaining": after["untrusted_count"],
                    "newly_validated": validated_names,
                    "failed_validations": failed_items,
                },
                comment=(comment or "Enable Trusted Constraints verification")[:255],
                requested_by=actor,
                started_at=now,
                completed_at=timezone.now(),
            )

            if failed_items:
                IntegrityIssue.objects.bulk_create(
                    [
                        IntegrityIssue(
                            operation_job=op_job,
                            domain=domain,
                            entity_type="DOMAIN",
                            entity_code=domain.code,
                            table_or_object=f["table_or_object"],
                            record_identifier=f["record_identifier"],
                            expected_relationship=f["expected_relationship"],
                            actual_relationship=f["actual_relationship"],
                            description=f["description"],
                            severity=IntegrityIssueSeverity.ERROR,
                            recommended_correction=f["recommended_correction"],
                        )
                        for f in failed_items
                    ]
                )

            record_bua_audit(
                entity_type=AuditEntityType.MAINTENANCE,
                entity_id=str(op_job.id),
                entity_code=domain.code,
                action_code="ENABLE_TRUSTED_CONSTRAINTS",
                action_description=(
                    f"Trusted constraint verification on Domain '{domain.code}': "
                    f"{after['trusted_count']}/{after['total_constraints']} trusted, "
                    f"{len(validated_names)} newly validated."
                ),
                operator=actor,
                domain=domain,
                new_values=op_job.result_summary_json,
                comment=op_job.comment,
                request=request,
                central_event=AuditEvent.BUA_ADVANCED_ADMIN,
                post_action_status=job_status,
                operation_job_id=op_job.id,
            )

        return {
            "job_id": str(op_job.id),
            "status": op_job.status,
            **after,
            "newly_validated": validated_names,
            "failed_validations": failed_items,
        }
    finally:
        _release_lock(lock)


# ── 3. Clear Work Tables & Policy Registry ───────────────────────────────────


class WorkTableCleanupAdapter(ABC):
    """Contract for work-table cleanup across BUA and future SunSystems modules."""

    key: str = ""
    label: str = ""
    policy_field: str = ""

    def is_implemented(self) -> bool:
        return False

    @abstractmethod
    def count_eligible(self, *, domain: Domain, business_unit: BusinessUnit | None, retention_days: int) -> int:
        """Return number of safe cleanup rows older than retention_days."""

    def execute_cleanup(self, *, domain: Domain, business_unit: BusinessUnit | None, retention_days: int) -> int:
        return 0


class _StaleOperatorSessionsAdapter(WorkTableCleanupAdapter):
    key = "STALE_OPERATOR_SESSIONS"
    label = "Inactive / Stale Operator Sessions"
    policy_field = "stale_session_days"

    def is_implemented(self) -> bool:
        return True

    def _qs(self, domain: Domain, business_unit: BusinessUnit | None, retention_days: int):
        cutoff = timezone.now() - timedelta(days=max(0, int(retention_days)))
        qs = OperatorSession.objects.filter(domain=domain, is_active=False)
        if business_unit is not None:
            qs = qs.filter(business_unit=business_unit)
        return qs.filter(last_heartbeat_at__lte=cutoff)

    def count_eligible(self, *, domain, business_unit, retention_days) -> int:
        return self._qs(domain, business_unit, retention_days).count()

    def execute_cleanup(self, *, domain, business_unit, retention_days) -> int:
        deleted, _ = self._qs(domain, business_unit, retention_days).delete()
        return deleted


class _ExpiredOperationLocksAdapter(WorkTableCleanupAdapter):
    key = "EXPIRED_OPERATION_LOCKS"
    label = "Released / Expired Operation Locks"
    policy_field = "expired_lock_days"

    def is_implemented(self) -> bool:
        return True

    def _qs(self, domain: Domain, business_unit: BusinessUnit | None, retention_days: int):
        cutoff = timezone.now() - timedelta(days=max(0, int(retention_days)))
        qs = BusinessUnitOperationLock.objects.filter(domain=domain, is_active=False, expires_at__lte=cutoff)
        if business_unit is not None:
            qs = qs.filter(business_unit=business_unit)
        return qs

    def count_eligible(self, *, domain, business_unit, retention_days) -> int:
        return self._qs(domain, business_unit, retention_days).count()

    def execute_cleanup(self, *, domain, business_unit, retention_days) -> int:
        deleted, _ = self._qs(domain, business_unit, retention_days).delete()
        return deleted


class _DraftSyncStagingAdapter(WorkTableCleanupAdapter):
    key = "DRAFT_SYNC_STAGING"
    label = "Failed / Abandoned Sync Staging Rows"
    policy_field = "draft_sync_days"

    def is_implemented(self) -> bool:
        return True

    def _qs(self, domain: Domain, business_unit: BusinessUnit | None, retention_days: int):
        cutoff = timezone.now() - timedelta(days=max(0, int(retention_days)))
        qs = SyncJob.objects.filter(
            domain=domain,
            sync_status__in=[SyncStatus.FAILED_VALIDATION, SyncStatus.FAILED_SYNCHRONIZATION],
            created_at__lte=cutoff,
        )
        if business_unit is not None:
            qs = qs.filter(source_bu=business_unit)
        return qs

    def count_eligible(self, *, domain, business_unit, retention_days) -> int:
        jobs = self._qs(domain, business_unit, retention_days)
        return (
            SyncConflictItem.objects.filter(sync_job__in=jobs).count()
            + SyncObjectSummary.objects.filter(sync_job__in=jobs).count()
        )

    def execute_cleanup(self, *, domain, business_unit, retention_days) -> int:
        jobs = self._qs(domain, business_unit, retention_days)
        c_del, _ = SyncConflictItem.objects.filter(sync_job__in=jobs).delete()
        s_del, _ = SyncObjectSummary.objects.filter(sync_job__in=jobs).delete()
        return c_del + s_del


class _PendingWorkTableAdapter(WorkTableCleanupAdapter):
    def __init__(self, key: str, label: str, policy_field: str):
        self.key = key
        self.label = label
        self.policy_field = policy_field

    def is_implemented(self) -> bool:
        return False

    def count_eligible(self, *, domain, business_unit, retention_days) -> int:
        return 0


WORK_TABLE_ADAPTERS: dict[str, WorkTableCleanupAdapter] = {}


def register_work_table_adapter(adapter: WorkTableCleanupAdapter) -> None:
    WORK_TABLE_ADAPTERS[adapter.key] = adapter


def reset_default_work_table_adapters() -> None:
    WORK_TABLE_ADAPTERS.clear()
    for ad in (
        _StaleOperatorSessionsAdapter(),
        _ExpiredOperationLocksAdapter(),
        _DraftSyncStagingAdapter(),
        _PendingWorkTableAdapter("TRANSFER_DESK", "Transfer Desk Work Tables (Pending Module)", "transfer_desk_days"),
        _PendingWorkTableAdapter("RECONCILIATION_MANAGER", "Reconciliation Manager Work Tables (Pending Module)", "reconciliation_mgr_days"),
        _PendingWorkTableAdapter("CONTROL_DESK", "Control Desk Work Tables (Pending Module)", "control_desk_days"),
        _PendingWorkTableAdapter("CONTROL_DESK_INTERFACE", "Control Desk Interface Staging (Pending Module)", "control_desk_interface_days"),
    ):
        WORK_TABLE_ADAPTERS[ad.key] = ad


reset_default_work_table_adapters()


def get_or_create_work_table_policy(*, domain: Domain, business_unit: BusinessUnit | None = None, actor=None) -> WorkTableCleanupPolicy:
    if business_unit is not None:
        if business_unit.domain_id != domain.id:
            raise ValidationError({"business_unit_id": "Business unit must belong to this Domain."})
        policy, _ = WorkTableCleanupPolicy.objects.get_or_create(
            domain=domain,
            business_unit=business_unit,
            defaults={"created_by": actor},
        )
        return policy
    policy, _ = WorkTableCleanupPolicy.objects.get_or_create(
        domain=domain,
        business_unit__isnull=True,
        defaults={"created_by": actor},
    )
    return policy


def _serialize_policy(policy: WorkTableCleanupPolicy) -> dict:
    return {
        "id": str(policy.id),
        "domain_id": str(policy.domain_id),
        "business_unit_id": str(policy.business_unit_id) if policy.business_unit_id else None,
        "transfer_desk_days": policy.transfer_desk_days,
        "reconciliation_mgr_days": policy.reconciliation_mgr_days,
        "control_desk_days": policy.control_desk_days,
        "control_desk_interface_days": policy.control_desk_interface_days,
        "stale_session_days": policy.stale_session_days,
        "expired_lock_days": policy.expired_lock_days,
        "draft_sync_days": policy.draft_sync_days,
        "is_scheduled": policy.is_scheduled,
        "last_run_at": policy.last_run_at.isoformat() if policy.last_run_at else None,
    }


def get_work_table_cleanup_preview(
    *,
    domain: Domain,
    business_unit: BusinessUnit | None = None,
    overrides: dict | None = None,
    actor=None,
    system_run: bool = False,
) -> dict:
    if not system_run:
        _require_capability(actor, "can_clear_work_tables", domain)
    policy = get_or_create_work_table_policy(domain=domain, business_unit=business_unit, actor=actor)
    policy_data = _serialize_policy(policy)
    if overrides:
        for f in (
            "transfer_desk_days",
            "reconciliation_mgr_days",
            "control_desk_days",
            "control_desk_interface_days",
            "stale_session_days",
            "expired_lock_days",
            "draft_sync_days",
        ):
            if f in overrides and overrides[f] is not None:
                policy_data[f] = max(0, int(overrides[f]))

    categories = []
    total_eligible = 0
    for ad in WORK_TABLE_ADAPTERS.values():
        days = int(policy_data.get(ad.policy_field, 7))
        if ad.is_implemented():
            cnt = ad.count_eligible(domain=domain, business_unit=business_unit, retention_days=days)
            total_eligible += cnt
            categories.append(
                {
                    "key": ad.key,
                    "label": ad.label,
                    "policy_field": ad.policy_field,
                    "retention_days": days,
                    "implemented": True,
                    "eligible_count": cnt,
                    "note": "Ready for safe cleanup.",
                }
            )
        else:
            categories.append(
                {
                    "key": ad.key,
                    "label": ad.label,
                    "policy_field": ad.policy_field,
                    "retention_days": days,
                    "implemented": False,
                    "eligible_count": None,
                    "note": "Module not installed yet; retention policy saved for future activation.",
                }
            )
    return {
        "scope_type": "BUSINESS_UNIT" if business_unit else "DOMAIN",
        "business_unit_code": business_unit.code if business_unit else domain.code,
        "policy": policy_data,
        "total_eligible": total_eligible,
        "categories": categories,
    }


def execute_clear_work_tables(
    *,
    domain: Domain,
    business_unit: BusinessUnit | None = None,
    policy_updates: dict | None = None,
    selected_keys: list[str] | None = None,
    dry_run: bool = True,
    confirm_execute: bool = False,
    comment: str = "",
    actor=None,
    request=None,
    system_run: bool = False,
) -> dict:
    if not system_run:
        _require_capability(actor, "can_clear_work_tables", domain)
    scope_type = "BUSINESS_UNIT" if business_unit else "DOMAIN"
    if business_unit and business_unit.domain_id != domain.id:
        raise ValidationError({"business_unit_id": "Business unit must belong to this Domain."})

    policy = get_or_create_work_table_policy(domain=domain, business_unit=business_unit, actor=actor)
    if policy_updates:
        for f in (
            "transfer_desk_days",
            "reconciliation_mgr_days",
            "control_desk_days",
            "control_desk_interface_days",
            "stale_session_days",
            "expired_lock_days",
            "draft_sync_days",
        ):
            if f in policy_updates and policy_updates[f] is not None:
                val = int(policy_updates[f])
                if not (0 <= val <= 3650):
                    raise ValidationError({f: "Retention days must be between 0 and 3650."})
                setattr(policy, f, val)
        if "is_scheduled" in policy_updates and policy_updates["is_scheduled"] is not None:
            policy.is_scheduled = bool(policy_updates["is_scheduled"])
        policy.save()

    if not dry_run and not confirm_execute:
        raise ValidationError({"confirm_execute": "Explicit confirmation is required before deleting work-table rows."})

    preview = get_work_table_cleanup_preview(
        domain=domain,
        business_unit=business_unit,
        actor=actor,
        system_run=system_run,
    )
    if dry_run:
        return {
            "dry_run": True,
            "executed": False,
            **preview,
        }

    lock = _acquire_bu_or_group_lock(
        domain=domain,
        scope_type=scope_type,
        group=business_unit.group if business_unit else None,
        business_unit=business_unit,
        operation_type=OperationLockType.WORK_TABLES,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        notes="Clear Work Tables (Scheduled)" if system_run else "Clear Work Tables",
    )
    now = timezone.now()
    entity_code, entity_name = _snapshot_fields(scope_type, domain, None, business_unit)
    allowed_set = set(selected_keys) if selected_keys else set(WORK_TABLE_ADAPTERS.keys())
    results = []
    total_deleted = 0

    try:
        with transaction.atomic():
            for ad in WORK_TABLE_ADAPTERS.values():
                if ad.key not in allowed_set:
                    continue
                days = int(getattr(policy, ad.policy_field, 7))
                if ad.is_implemented():
                    deleted = ad.execute_cleanup(domain=domain, business_unit=business_unit, retention_days=days)
                    total_deleted += deleted
                    results.append({"key": ad.key, "label": ad.label, "implemented": True, "deleted": deleted})
                else:
                    results.append({"key": ad.key, "label": ad.label, "implemented": False, "deleted": None})

            policy.last_run_at = timezone.now()
            policy.save(update_fields=["last_run_at", "updated_at"])

            op_job = BUAOperationJob.objects.create(
                operation_type=OperationJobType.CLEAR_WORK_TABLES,
                organization=domain.organization,
                domain=domain,
                group=business_unit.group if business_unit else None,
                business_unit=business_unit,
                entity_type_snapshot=scope_type,
                entity_code_snapshot=entity_code,
                entity_name_snapshot=entity_name,
                status=OperationJobStatus.COMPLETED,
                stage="Work Table Cleanup Complete",
                progress_percent=100,
                records_total=preview["total_eligible"],
                records_processed=total_deleted,
                records_succeeded=total_deleted,
                result_summary_json={
                    "scope_type": scope_type,
                    "system_scheduled": system_run,
                    "total_deleted": total_deleted,
                    "categories": results,
                },
                comment=(comment or f"Clear Work Tables ({total_deleted} rows cleared)")[:255],
                requested_by=actor if getattr(actor, "is_authenticated", False) else None,
                started_at=now,
                completed_at=timezone.now(),
            )

            record_bua_audit(
                entity_type=AuditEntityType.MAINTENANCE,
                entity_id=str(op_job.id),
                entity_code=entity_code,
                action_code="CLEAR_WORK_TABLES",
                action_description=f"Cleared {total_deleted} temporary/work-table rows on {scope_type} '{entity_code}'.",
                operator=actor,
                operator_email_override="system-scheduler" if system_run and actor is None else "",
                domain=domain,
                new_values=op_job.result_summary_json,
                comment=op_job.comment,
                request=request,
                central_event=AuditEvent.BUA_ADVANCED_ADMIN,
                post_action_status=OperationJobStatus.COMPLETED,
                operation_job_id=op_job.id,
            )

        return {
            "dry_run": False,
            "executed": True,
            "job_id": str(op_job.id),
            "status": op_job.status,
            "total_deleted": total_deleted,
            "results": results,
            "policy": _serialize_policy(policy),
        }
    finally:
        _release_lock(lock)


# ── 4. Housekeeping Registry & Safe Execution ────────────────────────────────


class HousekeepingAdapter(ABC):
    key: str = ""
    label: str = ""
    description: str = ""

    def is_implemented(self) -> bool:
        return False

    @abstractmethod
    def inspect(self, *, domain: Domain) -> int:
        """Return count of items eligible for non-destructive housekeeping."""

    def run(self, *, domain: Domain) -> dict:
        return {"processed": 0, "detail": "Not implemented."}


class _HousekeepStaleSessionsAdapter(HousekeepingAdapter):
    key = "SWEEP_STALE_SESSIONS"
    label = "Sweep Stale Operator Sessions & Complete Draining"
    description = "Deactivate timed-out operator sessions and finalize GOING_OFFLINE transitions when 0 active users remain."

    def is_implemented(self) -> bool:
        return True

    def inspect(self, *, domain: Domain) -> int:
        cutoff = timezone.now() - timedelta(seconds=get_session_idle_timeout_seconds())
        return OperatorSession.objects.filter(domain=domain, is_active=True, last_heartbeat_at__lt=cutoff).count()

    def run(self, *, domain: Domain) -> dict:
        swept = sweep_stale_sessions(domain=domain)
        return {"processed": swept, "detail": f"Deactivated {swept} stale session(s) and updated draining entities."}


class _HousekeepExpiredLocksAdapter(HousekeepingAdapter):
    key = "SWEEP_EXPIRED_LOCKS"
    label = "Release Expired Operation Locks"
    description = "Safely deactivate expired exclusive BusinessUnitOperationLock entries."

    def is_implemented(self) -> bool:
        return True

    def inspect(self, *, domain: Domain) -> int:
        return BusinessUnitOperationLock.objects.filter(
            domain=domain, is_active=True, expires_at__lt=timezone.now()
        ).count()

    def run(self, *, domain: Domain) -> dict:
        released = sweep_expired_operation_locks(domain=domain)
        return {"processed": released, "detail": f"Released {released} expired operation lock(s)."}


class _HousekeepStalledJobsAdapter(HousekeepingAdapter):
    key = "RECONCILE_STALLED_JOBS"
    label = "Reconcile Stalled Background Jobs"
    description = "Mark abandoned transient background jobs older than 6 hours as Failed so queues stay clean."

    def is_implemented(self) -> bool:
        return True

    def inspect(self, *, domain: Domain) -> int:
        cutoff = timezone.now() - timedelta(hours=6)
        return BUAOperationJob.objects.filter(
            domain=domain,
            status__in=[OperationJobStatus.PREPARING, OperationJobStatus.VALIDATING, OperationJobStatus.RUNNING, OperationJobStatus.FINALIZING],
            created_at__lt=cutoff,
        ).count()

    def run(self, *, domain: Domain) -> dict:
        cutoff = timezone.now() - timedelta(hours=6)
        updated = BUAOperationJob.objects.filter(
            domain=domain,
            status__in=[OperationJobStatus.PREPARING, OperationJobStatus.VALIDATING, OperationJobStatus.RUNNING, OperationJobStatus.FINALIZING],
            created_at__lt=cutoff,
        ).update(
            status=OperationJobStatus.FAILED,
            stage="Marked Failed by Housekeeping",
            completed_at=timezone.now(),
            error_details="Transient background job exceeded 6-hour runtime threshold.",
        )
        return {"processed": updated, "detail": f"Reconciled {updated} stalled job(s)."}


class _PendingFutureHousekeepingAdapter(HousekeepingAdapter):
    key = "OPERATIONAL_TEMP_CLEANUP"
    label = "GL / Order Fulfilment Temp Buffers"
    description = "Reserved extension hook for future accounting & fulfilment modules."

    def is_implemented(self) -> bool:
        return False

    def inspect(self, *, domain: Domain) -> int:
        return 0


HOUSEKEEPING_ADAPTERS: dict[str, HousekeepingAdapter] = {}


def reset_default_housekeeping_adapters() -> None:
    HOUSEKEEPING_ADAPTERS.clear()
    for ad in (
        _HousekeepStaleSessionsAdapter(),
        _HousekeepExpiredLocksAdapter(),
        _HousekeepStalledJobsAdapter(),
        _PendingFutureHousekeepingAdapter(),
    ):
        HOUSEKEEPING_ADAPTERS[ad.key] = ad


reset_default_housekeeping_adapters()


def get_housekeeping_preview(*, domain: Domain, actor) -> dict:
    _require_capability(actor, "can_perform_housekeeping", domain)
    tasks = []
    for ad in HOUSEKEEPING_ADAPTERS.values():
        if ad.is_implemented():
            pending = ad.inspect(domain=domain)
            tasks.append(
                {
                    "key": ad.key,
                    "label": ad.label,
                    "description": ad.description,
                    "implemented": True,
                    "pending_count": pending,
                }
            )
        else:
            tasks.append(
                {
                    "key": ad.key,
                    "label": ad.label,
                    "description": ad.description,
                    "implemented": False,
                    "pending_count": None,
                }
            )
    return {"domain_code": domain.code, "tasks": tasks}


def execute_housekeeping(*, domain: Domain, selected_keys: list[str] | None = None, comment: str = "", actor, request=None) -> dict:
    _require_capability(actor, "can_perform_housekeeping", domain)
    lock = _acquire_bu_or_group_lock(
        domain=domain,
        scope_type="DOMAIN",
        group=None,
        business_unit=None,
        operation_type=OperationLockType.HOUSEKEEPING,
        actor=actor,
        notes="BUA Housekeeping",
        sweep_expired=False,
    )
    now = timezone.now()
    allowed = set(selected_keys) if selected_keys else set(HOUSEKEEPING_ADAPTERS.keys())
    task_results = []
    total_processed = 0

    try:
        with transaction.atomic():
            for ad in HOUSEKEEPING_ADAPTERS.values():
                if ad.key not in allowed:
                    continue
                if ad.is_implemented():
                    out = ad.run(domain=domain)
                    total_processed += int(out.get("processed", 0))
                    task_results.append({"key": ad.key, "label": ad.label, "implemented": True, **out})
                else:
                    task_results.append(
                        {"key": ad.key, "label": ad.label, "implemented": False, "processed": None, "detail": "Pending future modules."}
                    )

            op_job = BUAOperationJob.objects.create(
                operation_type=OperationJobType.HOUSEKEEPING,
                organization=domain.organization,
                domain=domain,
                entity_type_snapshot="DOMAIN",
                entity_code_snapshot=domain.code,
                entity_name_snapshot=domain.name,
                status=OperationJobStatus.COMPLETED,
                stage="Housekeeping Complete",
                progress_percent=100,
                records_total=total_processed,
                records_processed=total_processed,
                records_succeeded=total_processed,
                result_summary_json={"total_processed": total_processed, "tasks": task_results},
                comment=(comment or f"BUA Housekeeping ({total_processed} items processed)")[:255],
                requested_by=actor,
                started_at=now,
                completed_at=timezone.now(),
            )
            record_bua_audit(
                entity_type=AuditEntityType.MAINTENANCE,
                entity_id=str(op_job.id),
                entity_code=domain.code,
                action_code="HOUSEKEEPING",
                action_description=f"Executed BUA Housekeeping on Domain '{domain.code}' ({total_processed} item(s) processed).",
                operator=actor,
                domain=domain,
                new_values=op_job.result_summary_json,
                comment=op_job.comment,
                request=request,
                central_event=AuditEvent.BUA_ADVANCED_ADMIN,
                post_action_status=OperationJobStatus.COMPLETED,
                operation_job_id=op_job.id,
            )

        return {
            "job_id": str(op_job.id),
            "status": op_job.status,
            "total_processed": total_processed,
            "tasks": task_results,
        }
    finally:
        _release_lock(lock)


# ── 5 & 6. Base Language Management & System Descriptions ───────────────────


def _catalog_text_for(lang_code: str, obj_type: str, key: str, translations: dict[str, str]) -> str:
    if lang_code in translations:
        return translations[lang_code]
    short = lang_code.split("-")[0]
    for k, val in translations.items():
        if k.startswith(short + "-"):
            return val
    base_en = translations.get("en-GB", key)
    return f"[{lang_code}] {base_en}"


def _ensure_language_seed(domain: Domain, language_code: str, actor=None):
    for obj_type, key, translations in BASE_CATALOG_ITEMS:
        LocalizationText.objects.get_or_create(
            domain=domain,
            language_code=language_code,
            object_type=obj_type,
            object_key=key,
            defaults={
                "is_user_custom": False,
                "description": _catalog_text_for(language_code, obj_type, key, translations),
                "updated_by": actor,
            },
        )


def list_localization_texts(*, domain: Domain, language_code: str = "") -> list[dict]:
    lang = (language_code or domain.language_code).strip()
    _ensure_language_seed(domain, lang)
    rows = LocalizationText.objects.filter(domain=domain, language_code=lang).order_by("object_type", "object_key")
    return [
        {
            "id": str(r.id),
            "language_code": r.language_code,
            "object_type": r.object_type,
            "object_key": r.object_key,
            "is_user_custom": r.is_user_custom,
            "description": r.description,
            "updated_at": r.updated_at.isoformat(),
        }
        for r in rows
    ]


def save_localization_text(
    *,
    domain: Domain,
    language_code: str,
    object_type: str,
    object_key: str,
    description: str,
    is_user_custom: bool = True,
    actor,
    request=None,
) -> dict:
    _require_capability(actor, "can_update_base_language", domain)
    lang = (language_code or domain.language_code).strip()
    obj_t = (object_type or LocalizationObjectType.SYSTEM_DESCRIPTION).strip().upper()
    if obj_t not in LocalizationObjectType.values:
        raise ValidationError({"object_type": "Invalid localization object type."})
    key = (object_key or "").strip().upper()
    if not key:
        raise ValidationError({"object_key": "Object key is required."})
    desc = (description or "").strip()
    if not desc:
        raise ValidationError({"description": "Description text is required."})

    with transaction.atomic():
        obj, created = LocalizationText.objects.update_or_create(
            domain=domain,
            language_code=lang,
            object_type=obj_t,
            object_key=key,
            defaults={
                "description": desc,
                "is_user_custom": bool(is_user_custom),
                "updated_by": actor,
            },
        )
        record_bua_audit(
            entity_type=AuditEntityType.LANGUAGE,
            entity_id=str(obj.id),
            entity_code=domain.code,
            action_code="LOCALIZATION_SAVED",
            action_description=f"{'Created' if created else 'Updated'} {lang} {obj_t}:{key} (custom={obj.is_user_custom}).",
            operator=actor,
            domain=domain,
            new_values={"language_code": lang, "object_type": obj_t, "object_key": key, "description": desc, "is_user_custom": obj.is_user_custom},
            request=request,
            central_event=AuditEvent.BUA_LANGUAGE_UPDATED,
        )
    return {
        "id": str(obj.id),
        "language_code": obj.language_code,
        "object_type": obj.object_type,
        "object_key": obj.object_key,
        "is_user_custom": obj.is_user_custom,
        "description": obj.description,
        "updated_at": obj.updated_at.isoformat(),
    }


def preview_amend_base_language(*, domain: Domain, target_language_code: str = "", actor) -> dict:
    _require_capability(actor, "can_amend_base_language", domain)
    target = (target_language_code or domain.language_code).strip()
    groups_count = domain.groups.count()
    bu_count = domain.business_units.count()
    existing_custom_count = LocalizationText.objects.filter(domain=domain, is_user_custom=True).count()
    target_rows_count = LocalizationText.objects.filter(domain=domain, language_code=target).count()
    return {
        "current_language_code": domain.language_code,
        "current_language_description": domain.language_description,
        "target_language_code": target,
        "supported_languages": SUPPORTED_LANGUAGES,
        "impact": {
            "groups_count": groups_count,
            "business_units_count": bu_count,
            "existing_custom_descriptions": existing_custom_count,
            "target_language_existing_rows": target_rows_count,
        },
    }


def amend_base_language(
    *,
    domain: Domain,
    language_code: str,
    language_description: str = "",
    propagate_to_units: bool = False,
    confirm_change: bool = False,
    comment: str = "",
    actor,
    request=None,
) -> dict:
    _require_capability(actor, "can_amend_base_language", domain)
    lang = (language_code or "").strip()
    if not LANGUAGE_CODE_REGEX.match(lang):
        raise ValidationError({"language_code": "Language code must follow ISO format (e.g. 'en-GB', 'fr-FR', 'de-DE')."})
    if not confirm_change:
        raise ValidationError({"confirm_change": "Explicit confirmation is required before changing Domain Base Language."})

    matched = next((item["description"] for item in SUPPORTED_LANGUAGES if item["code"].lower() == lang.lower()), "")
    desc = (language_description or matched or lang).strip()

    lock = _acquire_bu_or_group_lock(
        domain=domain,
        scope_type="DOMAIN",
        group=None,
        business_unit=None,
        operation_type=OperationLockType.BASE_LANGUAGE,
        actor=actor,
        notes=f"Amend Base Language -> {lang}",
    )
    now = timezone.now()
    try:
        with transaction.atomic():
            locked_domain = Domain.objects.select_for_update().get(pk=domain.pk)
            prev = {"language_code": locked_domain.language_code, "language_description": locked_domain.language_description}
            locked_domain.language_code = lang
            locked_domain.language_description = desc
            locked_domain.last_action_code = "AMEND_BASE_LANGUAGE"
            locked_domain.last_action_at = now
            locked_domain.last_action_comment = (comment or f"Base language changed to {desc} ({lang})")[:255]
            locked_domain.save()

            propagated_groups = 0
            propagated_units = 0
            if propagate_to_units:
                propagated_groups = locked_domain.groups.update(language_code=lang, language_description=desc)
                propagated_units = locked_domain.business_units.update(language_code=lang, language_description=desc)

            _ensure_language_seed(locked_domain, lang, actor=actor)

            op_job = BUAOperationJob.objects.create(
                operation_type=OperationJobType.AMEND_BASE_LANGUAGE,
                organization=locked_domain.organization,
                domain=locked_domain,
                entity_type_snapshot="DOMAIN",
                entity_code_snapshot=locked_domain.code,
                entity_name_snapshot=locked_domain.name,
                status=OperationJobStatus.COMPLETED,
                stage="Base Language Updated",
                progress_percent=100,
                records_total=1 + propagated_groups + propagated_units,
                records_processed=1 + propagated_groups + propagated_units,
                records_succeeded=1 + propagated_groups + propagated_units,
                result_summary_json={
                    "previous": prev,
                    "new": {"language_code": lang, "language_description": desc},
                    "propagated_groups": propagated_groups,
                    "propagated_units": propagated_units,
                },
                comment=locked_domain.last_action_comment,
                requested_by=actor,
                started_at=now,
                completed_at=timezone.now(),
            )
            record_bua_audit(
                entity_type=AuditEntityType.LANGUAGE,
                entity_id=str(locked_domain.id),
                entity_code=locked_domain.code,
                action_code="AMEND_BASE_LANGUAGE",
                action_description=f"Amended Domain '{locked_domain.code}' Base Language from {prev['language_code']} to {lang} ({desc}).",
                operator=actor,
                domain=locked_domain,
                previous_values=prev,
                new_values=op_job.result_summary_json,
                comment=locked_domain.last_action_comment,
                request=request,
                central_event=AuditEvent.BUA_LANGUAGE_UPDATED,
                post_action_status="UPDATED",
                operation_job_id=op_job.id,
            )

        return {
            "job_id": str(op_job.id),
            "language_code": lang,
            "language_description": desc,
            "propagated_groups": propagated_groups,
            "propagated_units": propagated_units,
        }
    finally:
        _release_lock(lock)


def preview_update_base_language_descriptions(*, domain: Domain, target_language_code: str = "", overwrite_custom: bool = False, actor) -> dict:
    _require_capability(actor, "can_update_base_language", domain)
    lang = (target_language_code or domain.language_code).strip()
    existing = {
        (r.object_type, r.object_key): r
        for r in LocalizationText.objects.filter(domain=domain, language_code=lang)
    }

    to_create = 0
    to_update_standard = 0
    custom_preserved = 0
    custom_to_overwrite = 0
    preview_rows = []

    for obj_type, key, translations in BASE_CATALOG_ITEMS:
        new_text = _catalog_text_for(lang, obj_type, key, translations)
        rec = existing.get((obj_type, key))
        if rec is None:
            to_create += 1
            action = "CREATE"
        elif rec.is_user_custom:
            if overwrite_custom:
                custom_to_overwrite += 1
                action = "OVERWRITE_CUSTOM"
            else:
                custom_preserved += 1
                action = "PRESERVE_CUSTOM"
        else:
            if rec.description != new_text:
                to_update_standard += 1
                action = "REFRESH_STANDARD"
            else:
                action = "UNCHANGED"

        preview_rows.append(
            {
                "object_type": obj_type,
                "object_key": key,
                "current_description": rec.description if rec else None,
                "standard_description": new_text,
                "is_user_custom": rec.is_user_custom if rec else False,
                "planned_action": action,
            }
        )

    # Include any extra custom keys added by admin in this language
    catalog_keys = {(ot, k) for ot, k, _ in BASE_CATALOG_ITEMS}
    for (ot, k), rec in existing.items():
        if (ot, k) not in catalog_keys:
            if rec.is_user_custom and not overwrite_custom:
                custom_preserved += 1
            preview_rows.append(
                {
                    "object_type": ot,
                    "object_key": k,
                    "current_description": rec.description,
                    "standard_description": rec.description,
                    "is_user_custom": rec.is_user_custom,
                    "planned_action": "PRESERVE_CUSTOM" if rec.is_user_custom else "UNCHANGED",
                }
            )

    return {
        "language_code": lang,
        "overwrite_custom": overwrite_custom,
        "counts": {
            "to_create": to_create,
            "to_update_standard": to_update_standard,
            "custom_preserved": custom_preserved,
            "custom_to_overwrite": custom_to_overwrite,
            "total_catalog": len(BASE_CATALOG_ITEMS),
        },
        "preview": preview_rows,
    }


def execute_update_base_language_descriptions(
    *,
    domain: Domain,
    target_language_code: str = "",
    overwrite_custom: bool = False,
    confirm_overwrite: bool = False,
    comment: str = "",
    actor,
    request=None,
) -> dict:
    _require_capability(actor, "can_update_base_language", domain)
    lang = (target_language_code or domain.language_code).strip()
    if overwrite_custom and not confirm_overwrite:
        raise ValidationError(
            {"confirm_overwrite": "Explicit confirmation is required when overwriting user-customized descriptions."}
        )

    lock = _acquire_bu_or_group_lock(
        domain=domain,
        scope_type="DOMAIN",
        group=None,
        business_unit=None,
        operation_type=OperationLockType.BASE_LANGUAGE,
        actor=actor,
        notes=f"Update Base Language Descriptions ({lang})",
    )
    now = timezone.now()
    created_cnt = 0
    updated_std_cnt = 0
    overwritten_custom_cnt = 0
    preserved_custom_cnt = 0

    try:
        with transaction.atomic():
            for obj_type, key, translations in BASE_CATALOG_ITEMS:
                new_text = _catalog_text_for(lang, obj_type, key, translations)
                rec = LocalizationText.objects.filter(
                    domain=domain, language_code=lang, object_type=obj_type, object_key=key
                ).first()
                if rec is None:
                    LocalizationText.objects.create(
                        domain=domain,
                        language_code=lang,
                        object_type=obj_type,
                        object_key=key,
                        is_user_custom=False,
                        description=new_text,
                        updated_by=actor,
                    )
                    created_cnt += 1
                elif rec.is_user_custom:
                    if overwrite_custom:
                        rec.description = new_text
                        rec.is_user_custom = False
                        rec.updated_by = actor
                        rec.save()
                        overwritten_custom_cnt += 1
                    else:
                        preserved_custom_cnt += 1
                elif rec.description != new_text:
                    rec.description = new_text
                    rec.updated_by = actor
                    rec.save()
                    updated_std_cnt += 1

            preserved_extra = LocalizationText.objects.filter(
                domain=domain, language_code=lang, is_user_custom=True
            ).count() - overwritten_custom_cnt

            summary = {
                "language_code": lang,
                "overwrite_custom": overwrite_custom,
                "created": created_cnt,
                "updated_standard": updated_std_cnt,
                "overwritten_custom": overwritten_custom_cnt,
                "preserved_custom": max(preserved_custom_cnt, preserved_extra),
            }
            op_job = BUAOperationJob.objects.create(
                operation_type=OperationJobType.UPDATE_BASE_LANGUAGE,
                organization=domain.organization,
                domain=domain,
                entity_type_snapshot="DOMAIN",
                entity_code_snapshot=domain.code,
                entity_name_snapshot=domain.name,
                status=OperationJobStatus.COMPLETED,
                stage="Base Language Descriptions Updated",
                progress_percent=100,
                records_total=len(BASE_CATALOG_ITEMS),
                records_processed=len(BASE_CATALOG_ITEMS),
                records_succeeded=created_cnt + updated_std_cnt + overwritten_custom_cnt,
                result_summary_json=summary,
                comment=(comment or f"Updated base language descriptions ({lang})")[:255],
                requested_by=actor,
                started_at=now,
                completed_at=timezone.now(),
            )
            record_bua_audit(
                entity_type=AuditEntityType.LANGUAGE,
                entity_id=str(op_job.id),
                entity_code=domain.code,
                action_code="UPDATE_BASE_LANGUAGE_DESCRIPTIONS",
                action_description=(
                    f"Updated base language descriptions ({lang}) on '{domain.code}': "
                    f"{created_cnt} created, {updated_std_cnt} refreshed, {summary['preserved_custom']} custom preserved."
                ),
                operator=actor,
                domain=domain,
                new_values=summary,
                comment=op_job.comment,
                request=request,
                central_event=AuditEvent.BUA_LANGUAGE_UPDATED,
                post_action_status=OperationJobStatus.COMPLETED,
                operation_job_id=op_job.id,
            )

        return {"job_id": str(op_job.id), "status": op_job.status, **summary}
    finally:
        _release_lock(lock)


# ── 7. Recreate Missing Foreign Keys (Domain or Single BU Only) ──────────────


def _expected_bua_foreign_keys() -> list[dict]:
    expected = []
    for model in apps.get_app_config("bua").get_models():
        table = model._meta.db_table
        for field in model._meta.local_fields:
            if field.is_relation and getattr(field, "db_constraint", True) and field.many_to_one:
                expected.append(
                    {
                        "model": model.__name__,
                        "table_name": table,
                        "column_name": field.column,
                        "target_table": field.target_field.model._meta.db_table,
                        "target_column": field.target_field.column,
                        "field_obj": field,
                    }
                )
    return expected


def _inspect_foreign_keys_against_db() -> list[dict]:
    expected = _expected_bua_foreign_keys()
    present_fks: set[tuple[str, str, str]] = set()
    present_indexes: set[tuple[str, str]] = set()

    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    t.relname,
                    a.attname,
                    ft.relname
                FROM pg_constraint c
                JOIN pg_class t ON t.oid = c.conrelid
                JOIN pg_class ft ON ft.oid = c.confrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
                WHERE n.nspname = current_schema()
                  AND t.relname LIKE 'bua_%'
                  AND c.contype = 'f'
                """
            )
            for tbl, col, target_tbl in cursor.fetchall():
                present_fks.add((str(tbl), str(col), str(target_tbl)))

            cursor.execute(
                """
                SELECT t.relname, a.attname
                FROM pg_index ix
                JOIN pg_class t ON t.oid = ix.indrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ix.indkey[0]
                WHERE n.nspname = current_schema()
                  AND t.relname LIKE 'bua_%'
                """
            )
            for tbl, col in cursor.fetchall():
                present_indexes.add((str(tbl), str(col)))
    else:
        seen_tables: set[str] = set()
        with connection.cursor() as cursor:
            for item in expected:
                tbl = item["table_name"]
                if tbl in seen_tables:
                    continue
                seen_tables.add(tbl)
                qtbl = connection.ops.quote_name(tbl)
                cursor.execute(f"PRAGMA foreign_key_list({qtbl})")
                for row in cursor.fetchall():
                    present_fks.add((tbl, str(row[3]), str(row[2])))
                cursor.execute(f"PRAGMA index_list({qtbl})")
                for idx_row in cursor.fetchall():
                    qidx = connection.ops.quote_name(str(idx_row[1]))
                    cursor.execute(f"PRAGMA index_info({qidx})")
                    for info in cursor.fetchall():
                        present_indexes.add((tbl, str(info[2])))

    inspected = []
    for item in expected:
        has_fk = (item["table_name"], item["column_name"], item["target_table"]) in present_fks
        has_idx = (item["table_name"], item["column_name"]) in present_indexes
        inspected.append(
            {
                "model": item["model"],
                "table_name": item["table_name"],
                "column_name": item["column_name"],
                "target_table": item["target_table"],
                "target_column": item["target_column"],
                "fk_present": has_fk,
                "index_present": has_idx,
                "_field_obj": item["field_obj"],
            }
        )
    return inspected


def inspect_foreign_keys(*, domain: Domain, scope_type: str = "DOMAIN", business_unit: BusinessUnit | None = None, actor) -> dict:
    _require_capability(actor, "can_recreate_foreign_keys", domain)
    norm_scope, _, scoped_bu = _resolve_scope(
        domain=domain, scope_type=scope_type, business_unit=business_unit, allow_group=False
    )
    inspected = _inspect_foreign_keys_against_db()
    rows = [{k: v for k, v in item.items() if k != "_field_obj"} for item in inspected]
    missing_fks = [r for r in rows if not r["fk_present"]]
    return {
        "scope_type": norm_scope,
        "target_code": scoped_bu.code if scoped_bu else domain.code,
        "database_vendor": connection.vendor,
        "total_expected": len(rows),
        "present_count": len(rows) - len(missing_fks),
        "missing_count": len(missing_fks),
        "foreign_keys": rows,
        "missing_foreign_keys": missing_fks,
    }


def recreate_missing_foreign_keys(
    *,
    domain: Domain,
    scope_type: str = "DOMAIN",
    business_unit: BusinessUnit | None = None,
    comment: str = "",
    actor,
    request=None,
) -> dict:
    _require_capability(actor, "can_recreate_foreign_keys", domain)
    norm_scope, scoped_grp, scoped_bu = _resolve_scope(
        domain=domain, scope_type=scope_type, business_unit=business_unit, allow_group=False
    )
    lock = _acquire_bu_or_group_lock(
        domain=domain,
        scope_type=norm_scope,
        group=scoped_grp,
        business_unit=scoped_bu,
        operation_type=OperationLockType.FOREIGN_KEYS,
        actor=actor,
        notes=f"Recreate Missing Foreign Keys ({norm_scope})",
    )
    now = timezone.now()
    entity_code, entity_name = _snapshot_fields(norm_scope, domain, scoped_grp, scoped_bu)

    try:
        inspected = _inspect_foreign_keys_against_db()
        missing = [item for item in inspected if not item["fk_present"]]
        recreated: list[str] = []
        failed: list[dict] = []

        if connection.vendor == "postgresql" and missing:
            for item in missing:
                tbl = item["table_name"]
                col = item["column_name"]
                target_tbl = item["target_table"]
                target_col = item["target_column"]
                con_name = f"fk_bua_{tbl}_{col}"[:60]
                qtbl = connection.ops.quote_name(tbl)
                qcol = connection.ops.quote_name(col)
                qtarget = connection.ops.quote_name(target_tbl)
                qtcol = connection.ops.quote_name(target_col)
                qcon = connection.ops.quote_name(con_name)
                try:
                    with transaction.atomic():
                        with connection.cursor() as cursor:
                            cursor.execute(
                                f"ALTER TABLE {qtbl} ADD CONSTRAINT {qcon} FOREIGN KEY ({qcol}) REFERENCES {qtarget} ({qtcol}) DEFERRABLE INITIALLY DEFERRED"
                            )
                    recreated.append(f"{tbl}.{col} -> {target_tbl}")
                except DatabaseError as exc:
                    failed.append(
                        {
                            "table_or_object": tbl,
                            "record_identifier": col,
                            "expected_relationship": f"{tbl}.{col} -> {target_tbl}.{target_col}",
                            "actual_relationship": "Recreation failed due to orphan/invalid data",
                            "description": f"Could not recreate FK on {tbl}.{col}: {exc}",
                            "recommended_correction": "Run Referential Integrity Check and repair orphan references first.",
                        }
                    )

        after = inspect_foreign_keys(domain=domain, scope_type=norm_scope, business_unit=scoped_bu, actor=actor)
        job_status = OperationJobStatus.COMPLETED_WITH_ERRORS if failed else OperationJobStatus.COMPLETED

        with transaction.atomic():
            op_job = BUAOperationJob.objects.create(
                operation_type=OperationJobType.RECREATE_FOREIGN_KEYS,
                organization=domain.organization,
                domain=domain,
                group=scoped_grp,
                business_unit=scoped_bu,
                entity_type_snapshot=norm_scope,
                entity_code_snapshot=entity_code,
                entity_name_snapshot=entity_name,
                status=job_status,
                stage="Foreign Key Inspection & Recreation Complete",
                progress_percent=100,
                records_total=after["total_expected"],
                records_processed=after["total_expected"],
                records_succeeded=after["present_count"],
                records_failed=len(failed),
                result_summary_json={
                    "scope_type": norm_scope,
                    "database_vendor": after["database_vendor"],
                    "total_expected": after["total_expected"],
                    "present_count": after["present_count"],
                    "missing_remaining": after["missing_count"],
                    "recreated": recreated,
                    "failed": failed,
                },
                comment=(comment or f"Recreate Missing Foreign Keys ({norm_scope})")[:255],
                requested_by=actor,
                started_at=now,
                completed_at=timezone.now(),
            )
            if failed:
                IntegrityIssue.objects.bulk_create(
                    [
                        IntegrityIssue(
                            operation_job=op_job,
                            domain=domain,
                            entity_type=norm_scope,
                            entity_code=entity_code,
                            table_or_object=f["table_or_object"],
                            record_identifier=f["record_identifier"],
                            expected_relationship=f["expected_relationship"],
                            actual_relationship=f["actual_relationship"],
                            description=f["description"],
                            severity=IntegrityIssueSeverity.ERROR,
                            recommended_correction=f["recommended_correction"],
                        )
                        for f in failed
                    ]
                )
            record_bua_audit(
                entity_type=AuditEntityType.MAINTENANCE,
                entity_id=str(op_job.id),
                entity_code=entity_code,
                action_code="RECREATE_FOREIGN_KEYS",
                action_description=(
                    f"Foreign key verification on {norm_scope} '{entity_code}': "
                    f"{after['present_count']}/{after['total_expected']} present, {len(recreated)} recreated."
                ),
                operator=actor,
                domain=domain,
                new_values=op_job.result_summary_json,
                comment=op_job.comment,
                request=request,
                central_event=AuditEvent.BUA_ADVANCED_ADMIN,
                post_action_status=job_status,
                operation_job_id=op_job.id,
            )

        return {
            "job_id": str(op_job.id),
            "status": op_job.status,
            **after,
            "recreated": recreated,
            "failed": failed,
        }
    finally:
        _release_lock(lock)
