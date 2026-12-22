"""
ledger/services.py

Transactional business logic & integrity enforcement for Multi-Ledger Administration:
  - Ledger Books (mandatory Ledger A + optional Budget Ledgers B-K in shared `ledger_books`)
  - Guided 5-step Budget Ledger creation
  - Budget Labels (`ledger_budget_labels`)
  - Ledger Setup (`ledger_setup`: BU-wide default + per-ledger overrides)
  - Business Unit Ledger Assignments synced cleanly with `bua.BusinessUnitConfig`
  - Report Models (`ledger_report_models`, `ledger_bu_report_models`)
  - Conditional PK1 Filter Data Dictionary Regeneration (`ledger_filter_dict_state`)
  - Strict tenant/BU isolation & immutable audit logging
"""
from __future__ import annotations

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.utils import timezone

from audit.models import AuditEvent
from bua.models import (
    AuditEntityType,
    BusinessUnit,
    BusinessUnitConfig,
    Domain,
)
from bua.permissions import (
    is_platform_admin,
    scope_business_units_for_user,
    scope_domains_for_user,
    user_capability_map,
)
from bua.services import (
    ConflictError,
    _ensure_domain_admin_access,
    get_or_create_bu_config,
    record_bua_audit,
)

from .models import (
    ALL_LEDGER_CODES,
    BUDGET_ONLY_CODES,
    BudgetLabel,
    BusinessUnitReportModel,
    FilterDictionaryState,
    FilterDictionaryStatus,
    LedgerBook,
    LedgerBookStatus,
    LedgerSetup,
    LedgerTransaction,
    LedgerType,
    ReportModel,
)


def _require_perm(user, cap_key: str) -> None:
    caps = user_capability_map(user)
    if not caps.get(cap_key):
        raise PermissionDenied(f"Missing required permission: {cap_key}.")


def resolve_authorized_bu(user, bu_id, *, require_admin: bool = False) -> BusinessUnit:
    """Fetch a BusinessUnit strictly respecting organization isolation, role, and DataAccessGroup grants."""
    bu = (
        BusinessUnit.objects.select_related("domain", "domain__organization", "group")
        .filter(id=bu_id)
        .first()
    )
    if bu is None:
        raise ValidationError({"business_unit_id": "Business unit not found."})

    if require_admin:
        _ensure_domain_admin_access(user, bu.domain)
    else:
        if not scope_business_units_for_user(user).filter(id=bu.id).exists():
            raise PermissionDenied("You are not authorized to access this Business Unit.")
    return bu


def resolve_authorized_domain(user, organization_id=None, *, require_admin: bool = False) -> Domain:
    if organization_id and not is_platform_admin(user):
        if str(getattr(user, "organization_id", "")) != str(organization_id):
            raise PermissionDenied("Cross-organization ledger administration is denied.")
    dom = scope_domains_for_user(user, organization_id=organization_id).first()
    if dom is None:
        raise ValidationError({"organization_id": "No authorized organization Domain found."})
    if require_admin:
        _ensure_domain_admin_access(user, dom)
    return dom


def ensure_ledger_a_for_bu(bu: BusinessUnit, actor=None) -> LedgerBook:
    """Ensure mandatory Ledger A (Actual) and BU-wide LedgerSetup exist."""
    book, _ = LedgerBook.objects.get_or_create(
        business_unit=bu,
        ledger_code="A",
        defaults={
            "organization": bu.domain.organization,
            "domain": bu.domain,
            "ledger_name": "Actual Financial Ledger",
            "ledger_type": LedgerType.ACTUAL,
            "description": "Primary Actual financial ledger automatically created with the Business Unit.",
            "status": LedgerBookStatus.ACTIVE,
            "created_by": actor if getattr(actor, "is_authenticated", False) else None,
        },
    )
    LedgerSetup.objects.get_or_create(
        business_unit=bu,
        ledger_book__isnull=True,
        defaults={
            "organization": bu.domain.organization,
            "domain": bu.domain,
            "is_configured": False,
        },
    )
    return book


def _assigned_purposes_for_code(cfg: BusinessUnitConfig, code: str) -> list[str]:
    purposes = []
    if cfg.primary_budget_ledger == code:
        purposes.append("Primary Budget")
    if cfg.purchase_commitment_ledger == code:
        purposes.append("Purchase Commitment")
    if cfg.expected_revenue_ledger == code:
        purposes.append("Expected Revenue")
    return purposes


# ── Ledger Books & Guided Budget Ledger Creation ─────────────────────────────


def list_ledger_books(
    *,
    bu: BusinessUnit,
    user,
    search: str = "",
    ledger_type: str = "",
    status_filter: str = "",
) -> dict:
    _require_perm(user, "can_view_ledger_books")
    ensure_ledger_a_for_bu(bu, actor=user)
    cfg = get_or_create_bu_config(bu)

    qs = (
        LedgerBook.objects.filter(business_unit=bu)
        .select_related("budget_label", "ledger_setup", "created_by", "updated_by")
        .annotate(tx_count=Count("transactions"))
        .order_by("ledger_code")
    )
    if ledger_type in (LedgerType.ACTUAL, LedgerType.BUDGET):
        qs = qs.filter(ledger_type=ledger_type)
    if status_filter in (LedgerBookStatus.ACTIVE, LedgerBookStatus.INACTIVE):
        qs = qs.filter(status=status_filter)

    books = list(qs)
    if search:
        q = search.strip().lower()
        books = [
            b
            for b in books
            if q in b.ledger_code.lower()
            or q in b.ledger_name.lower()
            or q in b.description.lower()
            or (hasattr(b, "budget_label") and (q in b.budget_label.label_code.lower() or q in b.budget_label.label_name.lower()))
        ]

    used_codes = set(LedgerBook.objects.filter(business_unit=bu).values_list("ledger_code", flat=True))
    available_budget_codes = [c for c in BUDGET_ONLY_CODES if c not in used_codes]

    items = []
    for b in books:
        lbl = getattr(b, "budget_label", None)
        purposes = _assigned_purposes_for_code(cfg, b.ledger_code)
        items.append(
            {
                "id": str(b.id),
                "organization_id": str(b.organization_id),
                "domain_id": str(b.domain_id),
                "business_unit_id": str(b.business_unit_id),
                "business_unit_code": bu.code,
                "business_unit_name": bu.name,
                "ledger_code": b.ledger_code,
                "ledger_name": b.ledger_name,
                "ledger_type": b.ledger_type,
                "ledger_type_display": b.get_ledger_type_display(),
                "description": b.description,
                "status": b.status,
                "status_display": b.get_status_display(),
                "budget_label": (
                    {
                        "id": str(lbl.id),
                        "label_code": lbl.label_code,
                        "label_name": lbl.label_name,
                        "description": lbl.description,
                    }
                    if lbl
                    else None
                ),
                "assigned_purposes": purposes,
                "assigned_purpose_summary": ", ".join(purposes) if purposes else "None",
                "has_custom_setup": hasattr(b, "ledger_setup"),
                "transaction_count": int(b.tx_count),
                "created_at": b.created_at.isoformat(),
                "updated_at": b.updated_at.isoformat(),
            }
        )

    return {
        "business_unit": {
            "id": str(bu.id),
            "code": bu.code,
            "name": bu.name,
            "organization_id": str(bu.domain.organization_id),
        },
        "available_budget_codes": available_budget_codes,
        "results": items,
    }


def get_ledger_book_detail(*, book: LedgerBook, user) -> dict:
    _require_perm(user, "can_view_ledger_books")
    if not scope_business_units_for_user(user).filter(id=book.business_unit_id).exists():
        raise PermissionDenied("Not authorized to access this ledger book.")
    cfg = get_or_create_bu_config(book.business_unit)
    lbl = getattr(book, "budget_label", None)
    setup_bundle = get_ledger_setup_bundle(bu=book.business_unit, ledger_book=book, user=user)
    tx_count = book.transactions.count()
    purposes = _assigned_purposes_for_code(cfg, book.ledger_code)

    from bua.models import BUAAuditLog
    from bua.serializers import BUAAuditLogSerializer

    audit_qs = BUAAuditLog.objects.filter(
        domain=book.domain,
        entity_id=str(book.id),
    ).order_by("-occurred_at")[:25]

    return {
        "id": str(book.id),
        "organization_id": str(book.organization_id),
        "domain_id": str(book.domain_id),
        "business_unit_id": str(book.business_unit_id),
        "business_unit_code": book.business_unit.code,
        "business_unit_name": book.business_unit.name,
        "ledger_code": book.ledger_code,
        "ledger_name": book.ledger_name,
        "ledger_type": book.ledger_type,
        "ledger_type_display": book.get_ledger_type_display(),
        "description": book.description,
        "status": book.status,
        "status_display": book.get_status_display(),
        "assigned_purposes": purposes,
        "transaction_count": tx_count,
        "budget_label": (
            {
                "id": str(lbl.id),
                "label_code": lbl.label_code,
                "label_name": lbl.label_name,
                "description": lbl.description,
            }
            if lbl
            else None
        ),
        "setup": setup_bundle,
        "setup_complete": bool(book.ledger_code == "A" or lbl is not None),
        "created_at": book.created_at.isoformat(),
        "updated_at": book.updated_at.isoformat(),
        "audit_history": BUAAuditLogSerializer(audit_qs, many=True).data,
    }


@transaction.atomic
def create_budget_ledger_guided(
    *,
    bu: BusinessUnit,
    ledger_code: str,
    ledger_name: str,
    description: str = "",
    label_code: str = "",
    label_name: str = "",
    label_description: str = "",
    setup_overrides: dict | None = None,
    comment: str = "",
    actor,
    request=None,
) -> LedgerBook:
    """Guided 5-step creation of an optional Budget Ledger (B-K) + optional Budget Label + LedgerSetup."""
    _require_perm(actor, "can_create_budget_ledger")
    _ensure_domain_admin_access(actor, bu.domain)

    code = (ledger_code or "").strip().upper()
    if code == "A":
        raise ValidationError({"ledger_code": "Ledger A is mandatory and auto-created; only B-K can be created here."})
    if code not in BUDGET_ONLY_CODES:
        raise ValidationError({"ledger_code": "Budget ledger code must be a single letter between B and K."})

    if LedgerBook.objects.filter(business_unit=bu, ledger_code=code).exists():
        raise ConflictError(f"Ledger '{code}' already exists in Business Unit '{bu.code}'.")

    book = LedgerBook(
        organization=bu.domain.organization,
        domain=bu.domain,
        business_unit=bu,
        ledger_code=code,
        ledger_name=(ledger_name or "").strip(),
        ledger_type=LedgerType.BUDGET,
        description=(description or "").strip(),
        status=LedgerBookStatus.ACTIVE,
        created_by=actor,
        updated_by=actor,
    )
    book.full_clean()
    try:
        book.save()
    except IntegrityError as exc:
        raise ConflictError(f"Ledger '{code}' already exists in Business Unit '{bu.code}'.") from exc

    lbl_created = None
    if (label_code or "").strip() or (label_name or "").strip():
        lbl_created = save_budget_label(
            bu=bu,
            ledger_book=book,
            label_code=(label_code or f"BDG{code}").strip(),
            label_name=(label_name or book.ledger_name).strip(),
            description=label_description or description,
            actor=actor,
            request=request,
        )

    if setup_overrides:
        save_ledger_setup(
            bu=bu,
            ledger_book=book,
            data=setup_overrides,
            actor=actor,
            comment=f"Initial setup for Budget Ledger {code}",
            request=request,
        )

    record_bua_audit(
        entity_type=AuditEntityType.LEDGER_BOOK,
        entity_id=str(book.id),
        entity_code=f"{bu.code}:{book.ledger_code}",
        action_code="CREATE_BUDGET_LEDGER",
        action_description=f"Created Budget Ledger {book.ledger_code} ({book.ledger_name}) on BU {bu.code}",
        operator=actor,
        domain=bu.domain,
        new_values={
            "ledger_code": book.ledger_code,
            "ledger_name": book.ledger_name,
            "ledger_type": book.ledger_type,
            "status": book.status,
            "budget_label": lbl_created.label_code if lbl_created else None,
        },
        comment=comment or f"Created Budget Ledger {book.ledger_code}",
        request=request,
        central_event=AuditEvent.LEDGER_BOOK_CREATED,
        group_code_snapshot=bu.group.code,
        target_bu_code=bu.code,
        post_action_status=book.status,
    )
    return book


@transaction.atomic
def amend_ledger_book(
    *,
    book: LedgerBook,
    data: dict,
    comment: str = "",
    actor,
    request=None,
) -> LedgerBook:
    _require_perm(actor, "can_amend_ledger")
    _ensure_domain_admin_access(actor, book.domain)

    locked = LedgerBook.objects.select_for_update().select_related("business_unit", "business_unit__domain").get(pk=book.pk)
    prev = {
        "ledger_name": locked.ledger_name,
        "description": locked.description,
        "status": locked.status,
    }

    if "ledger_code" in data and (data["ledger_code"] or "").strip().upper() != locked.ledger_code:
        raise ValidationError({"ledger_code": "Ledger code is immutable and cannot be modified."})

    if "ledger_name" in data:
        locked.ledger_name = (data["ledger_name"] or "").strip()
    if "description" in data:
        locked.description = (data["description"] or "").strip()

    status_changed = False
    if "status" in data and data["status"] != locked.status:
        _require_perm(actor, "can_deactivate_ledger")
        locked.status = data["status"]
        status_changed = True

    locked.updated_by = actor
    try:
        locked.full_clean()
    except ValidationError as exc:
        if hasattr(exc, "message_dict") and "status" in exc.message_dict:
            raise ConflictError(" ".join(str(m) for m in exc.message_dict["status"])) from exc
        raise
    locked.save()

    record_bua_audit(
        entity_type=AuditEntityType.LEDGER_BOOK,
        entity_id=str(locked.id),
        entity_code=f"{locked.business_unit.code}:{locked.ledger_code}",
        action_code="LEDGER_STATUS_CHANGED" if status_changed else "AMEND_LEDGER_BOOK",
        action_description=f"Updated Ledger {locked.ledger_code} ({locked.ledger_name}) on BU {locked.business_unit.code}",
        operator=actor,
        domain=locked.domain,
        previous_values=prev,
        new_values={
            "ledger_name": locked.ledger_name,
            "description": locked.description,
            "status": locked.status,
        },
        comment=comment or f"Updated Ledger {locked.ledger_code}",
        request=request,
        central_event=AuditEvent.LEDGER_BOOK_STATUS_CHANGED if status_changed else AuditEvent.LEDGER_BOOK_AMENDED,
        group_code_snapshot=locked.business_unit.group.code,
        target_bu_code=locked.business_unit.code,
        post_action_status=locked.status,
    )
    return locked


# ── Budget Labels ────────────────────────────────────────────────────────────


def list_budget_labels(*, bu: BusinessUnit, user) -> dict:
    _require_perm(user, "can_view_ledger_books")
    ensure_ledger_a_for_bu(bu, actor=user)
    budget_books = list(
        LedgerBook.objects.filter(business_unit=bu, ledger_type=LedgerType.BUDGET)
        .select_related("budget_label")
        .order_by("ledger_code")
    )
    labels = list(
        BudgetLabel.objects.filter(business_unit=bu)
        .select_related("ledger_book")
        .order_by("ledger_book__ledger_code", "label_code")
    )
    return {
        "business_unit_id": str(bu.id),
        "business_unit_code": bu.code,
        "available_budget_books": [
            {
                "id": str(b.id),
                "ledger_code": b.ledger_code,
                "ledger_name": b.ledger_name,
                "status": b.status,
                "has_label": hasattr(b, "budget_label"),
            }
            for b in budget_books
        ],
        "results": [
            {
                "id": str(lbl.id),
                "business_unit_id": str(lbl.business_unit_id),
                "ledger_book_id": str(lbl.ledger_book_id),
                "ledger_code": lbl.ledger_book.ledger_code,
                "ledger_name": lbl.ledger_book.ledger_name,
                "ledger_status": lbl.ledger_book.status,
                "label_code": lbl.label_code,
                "label_name": lbl.label_name,
                "description": lbl.description,
                "updated_at": lbl.updated_at.isoformat(),
            }
            for lbl in labels
        ],
    }


@transaction.atomic
def save_budget_label(
    *,
    bu: BusinessUnit,
    ledger_book: LedgerBook,
    label_code: str,
    label_name: str,
    description: str = "",
    instance: BudgetLabel | None = None,
    actor,
    request=None,
) -> BudgetLabel:
    _require_perm(actor, "can_manage_budget_labels")
    _ensure_domain_admin_access(actor, bu.domain)

    if ledger_book.business_unit_id != bu.id:
        raise PermissionDenied("Target ledger book does not belong to this Business Unit.")
    if ledger_book.ledger_type != LedgerType.BUDGET or ledger_book.ledger_code == "A":
        raise ValidationError({"ledger_book_id": "Budget labels can only be assigned to Budget Ledgers B-K (not Ledger A)."})

    norm_code = (label_code or "").strip().upper()
    norm_name = (label_name or "").strip()

    if instance is None:
        # Update existing label on that ledger book only when amending that same book or raise conflict if different code exists
        existing_on_book = BudgetLabel.objects.filter(ledger_book=ledger_book).first()
        if existing_on_book is not None:
            raise ConflictError(
                f"Ledger {ledger_book.ledger_code} already has Budget Label '{existing_on_book.label_code}'. Amend the existing label instead."
            )
        lbl = BudgetLabel(
            organization=bu.domain.organization,
            business_unit=bu,
            ledger_book=ledger_book,
            created_by=actor,
        )
        prev = {}
        is_create = True
    else:
        if instance.business_unit_id != bu.id:
            raise PermissionDenied("Budget label belongs to another Business Unit.")
        lbl = BudgetLabel.objects.select_for_update().get(pk=instance.pk)
        prev = {
            "ledger_code": lbl.ledger_book.ledger_code,
            "label_code": lbl.label_code,
            "label_name": lbl.label_name,
        }
        if lbl.ledger_book_id != ledger_book.id and BudgetLabel.objects.filter(ledger_book=ledger_book).exclude(pk=lbl.pk).exists():
            raise ConflictError(f"Ledger {ledger_book.ledger_code} already has an assigned Budget Label.")
        lbl.ledger_book = ledger_book
        is_create = False

    if BudgetLabel.objects.filter(business_unit=bu, label_code=norm_code).exclude(pk=lbl.pk).exists():
        raise ConflictError(f"Budget Label code '{norm_code}' already exists in Business Unit '{bu.code}'.")

    lbl.label_code = norm_code
    lbl.label_name = norm_name
    lbl.description = (description or "").strip()
    lbl.updated_by = actor
    lbl.full_clean()
    lbl.save()

    record_bua_audit(
        entity_type=AuditEntityType.BUDGET_LABEL,
        entity_id=str(lbl.id),
        entity_code=f"{bu.code}:{lbl.ledger_book.ledger_code}",
        action_code="CREATE_BUDGET_LABEL" if is_create else "AMEND_BUDGET_LABEL",
        action_description=f"{'Created' if is_create else 'Updated'} Budget Label {lbl.label_code} -> Ledger {lbl.ledger_book.ledger_code}",
        operator=actor,
        domain=bu.domain,
        previous_values=prev,
        new_values={
            "ledger_code": lbl.ledger_book.ledger_code,
            "label_code": lbl.label_code,
            "label_name": lbl.label_name,
        },
        request=request,
        central_event=AuditEvent.BUDGET_LABEL_SAVED,
        target_bu_code=bu.code,
    )
    return lbl


# ── Ledger Setup (BU-Wide Default + Per-Ledger Override) ─────────────────────


def _serialize_setup_record(setup: LedgerSetup) -> dict:
    return {
        "id": str(setup.id),
        "business_unit_id": str(setup.business_unit_id),
        "ledger_book_id": str(setup.ledger_book_id) if setup.ledger_book_id else None,
        "ledger_code": setup.ledger_book.ledger_code if setup.ledger_book_id else None,
        "scope": "LEDGER_OVERRIDE" if setup.ledger_book_id else "BU_DEFAULT",
        "posting_control": setup.posting_control,
        "journal_numbering_prefix": setup.journal_numbering_prefix,
        "allow_provisional_postings": setup.allow_provisional_postings,
        "require_balanced_journals": setup.require_balanced_journals,
        "period_restriction_mode": setup.period_restriction_mode,
        "min_open_period": setup.min_open_period,
        "max_open_period": setup.max_open_period,
        "enforce_budget_check": setup.enforce_budget_check,
        "allow_manual_journals": setup.allow_manual_journals,
        "allow_import_postings": setup.allow_import_postings,
        "require_reference": setup.require_reference,
        "require_description": setup.require_description,
        "reporting_visibility": setup.reporting_visibility,
        "custom_rules_json": setup.custom_rules_json,
        "is_configured": setup.is_configured,
        "updated_at": setup.updated_at.isoformat(),
    }


def get_ledger_setup_bundle(*, bu: BusinessUnit, ledger_book: LedgerBook | None = None, user) -> dict:
    _require_perm(user, "can_view_ledger_books")
    ensure_ledger_a_for_bu(bu, actor=user)
    bu_default = LedgerSetup.objects.get(business_unit=bu, ledger_book__isnull=True)
    override = None
    if ledger_book is not None:
        if ledger_book.business_unit_id != bu.id:
            raise PermissionDenied("Ledger book belongs to another Business Unit.")
        override = LedgerSetup.objects.filter(business_unit=bu, ledger_book=ledger_book).first()

    effective = _serialize_setup_record(override or bu_default)
    effective["inherited_from_bu_default"] = override is None
    return {
        "business_unit_id": str(bu.id),
        "business_unit_code": bu.code,
        "bu_effective_max_periods": get_or_create_bu_config(bu).effective_max_periods,
        "bu_default": _serialize_setup_record(bu_default),
        "ledger_override": _serialize_setup_record(override) if override else None,
        "effective": effective,
    }


@transaction.atomic
def save_ledger_setup(
    *,
    bu: BusinessUnit,
    ledger_book: LedgerBook | None = None,
    data: dict,
    clear_override: bool = False,
    comment: str = "",
    actor,
    request=None,
) -> dict:
    _require_perm(actor, "can_configure_ledger_setup")
    _ensure_domain_admin_access(actor, bu.domain)
    ensure_ledger_a_for_bu(bu, actor=actor)

    if ledger_book is not None and ledger_book.business_unit_id != bu.id:
        raise PermissionDenied("Ledger book belongs to another Business Unit.")

    if clear_override and ledger_book is not None:
        deleted, _ = LedgerSetup.objects.filter(business_unit=bu, ledger_book=ledger_book).delete()
        if deleted:
            record_bua_audit(
                entity_type=AuditEntityType.LEDGER_SETUP,
                entity_id=str(ledger_book.id),
                entity_code=f"{bu.code}:{ledger_book.ledger_code}",
                action_code="CLEAR_LEDGER_SETUP_OVERRIDE",
                action_description=f"Reverted Ledger {ledger_book.ledger_code} setup on BU {bu.code} to BU-wide default rules.",
                operator=actor,
                domain=bu.domain,
                comment=comment or "Reverted to BU default rules",
                request=request,
                central_event=AuditEvent.LEDGER_SETUP_UPDATED,
                target_bu_code=bu.code,
            )
        return get_ledger_setup_bundle(bu=bu, ledger_book=ledger_book, user=actor)

    setup_obj, _ = LedgerSetup.objects.get_or_create(
        business_unit=bu,
        ledger_book=ledger_book,
        defaults={
            "organization": bu.domain.organization,
            "domain": bu.domain,
        },
    )
    prev = _serialize_setup_record(setup_obj)
    for fld in (
        "posting_control",
        "journal_numbering_prefix",
        "allow_provisional_postings",
        "require_balanced_journals",
        "period_restriction_mode",
        "min_open_period",
        "max_open_period",
        "enforce_budget_check",
        "allow_manual_journals",
        "allow_import_postings",
        "require_reference",
        "require_description",
        "reporting_visibility",
        "custom_rules_json",
    ):
        if fld in data:
            setattr(setup_obj, fld, data[fld])

    setup_obj.is_configured = True
    setup_obj.updated_by = actor
    setup_obj.full_clean()
    setup_obj.save()

    scope_code = f"{bu.code}:{ledger_book.ledger_code}" if ledger_book else f"{bu.code}:DEFAULT"
    record_bua_audit(
        entity_type=AuditEntityType.LEDGER_SETUP,
        entity_id=str(setup_obj.id),
        entity_code=scope_code,
        action_code="LEDGER_SETUP_UPDATED",
        action_description=f"Updated Ledger Setup ({scope_code})",
        operator=actor,
        domain=bu.domain,
        previous_values=prev,
        new_values=_serialize_setup_record(setup_obj),
        comment=comment or f"Updated Ledger Setup ({scope_code})",
        request=request,
        central_event=AuditEvent.LEDGER_SETUP_UPDATED,
        target_bu_code=bu.code,
    )
    return get_ledger_setup_bundle(bu=bu, ledger_book=ledger_book, user=actor)


# ── Business Unit Ledger Assignments (Part D) ────────────────────────────────


def get_bu_ledger_assignments(*, bu: BusinessUnit, user) -> dict:
    _require_perm(user, "can_view_ledger_books")
    ensure_ledger_a_for_bu(bu, actor=user)
    cfg = get_or_create_bu_config(bu)
    books_by_code = {
        b.ledger_code: b
        for b in LedgerBook.objects.filter(business_unit=bu, ledger_type=LedgerType.BUDGET)
        .select_related("budget_label")
        .order_by("ledger_code")
    }

    def _slot_status(code: str) -> dict:
        if not code:
            return {"ledger_code": "", "status": "UNASSIGNED", "valid": True, "warning": ""}
        bk = books_by_code.get(code)
        if bk is None:
            return {
                "ledger_code": code,
                "status": "MISSING",
                "valid": False,
                "warning": f"Assigned Ledger '{code}' has not been created yet in this Business Unit.",
            }
        if bk.status != LedgerBookStatus.ACTIVE:
            return {
                "ledger_code": code,
                "status": "INACTIVE",
                "valid": False,
                "warning": f"Assigned Ledger '{code}' is Inactive.",
            }
        lbl = getattr(bk, "budget_label", None)
        return {
            "ledger_code": code,
            "ledger_book_id": str(bk.id),
            "ledger_name": bk.ledger_name,
            "budget_label": lbl.label_name if lbl else "",
            "status": "ACTIVE",
            "valid": True,
            "warning": "",
        }

    return {
        "business_unit_id": str(bu.id),
        "business_unit_code": bu.code,
        "business_unit_name": bu.name,
        "primary_budget_ledger": cfg.primary_budget_ledger,
        "purchase_commitment_ledger": cfg.purchase_commitment_ledger,
        "expected_revenue_ledger": cfg.expected_revenue_ledger,
        "slot_details": {
            "primary_budget": _slot_status(cfg.primary_budget_ledger),
            "purchase_commitment": _slot_status(cfg.purchase_commitment_ledger),
            "expected_revenue": _slot_status(cfg.expected_revenue_ledger),
        },
        "eligible_budget_ledgers": [
            {
                "id": str(b.id),
                "ledger_code": b.ledger_code,
                "ledger_name": b.ledger_name,
                "status": b.status,
                "label_code": b.budget_label.label_code if hasattr(b, "budget_label") else "",
                "label_name": b.budget_label.label_name if hasattr(b, "budget_label") else "",
            }
            for b in books_by_code.values()
        ],
    }


def _resolve_active_budget_book_for_assignment(bu: BusinessUnit, code_or_id: str, field_name: str) -> LedgerBook | None:
    raw = (str(code_or_id) if code_or_id is not None else "").strip()
    if not raw:
        return None
    if len(raw) == 1:
        code = raw.upper()
        if code == "A":
            raise ValidationError({field_name: "Ledger A (Actual) cannot be assigned as a Budget Ledger."})
        if code not in BUDGET_ONLY_CODES:
            raise ValidationError({field_name: "Budget ledger code must be between B and K."})
        book = LedgerBook.objects.filter(business_unit=bu, ledger_code=code).first()
    else:
        book = LedgerBook.objects.filter(id=raw).first()
        if book is not None and book.business_unit_id != bu.id:
            raise ValidationError({field_name: "Selected ledger book belongs to another Business Unit."})
    if book is None:
        raise ValidationError({field_name: f"Budget Ledger '{raw}' does not exist in Business Unit '{bu.code}'. Create it first."})
    if book.ledger_code == "A" or book.ledger_type != LedgerType.BUDGET:
        raise ValidationError({field_name: "Ledger A (Actual) cannot be selected for Budget Ledger assignments."})
    if book.status != LedgerBookStatus.ACTIVE:
        raise ValidationError({field_name: f"Ledger '{book.ledger_code}' is Inactive and cannot be assigned."})
    return book


@transaction.atomic
def update_bu_ledger_assignments(
    *,
    bu: BusinessUnit,
    primary_budget: str = "",
    purchase_commitment: str = "",
    expected_revenue: str = "",
    comment: str = "",
    actor,
    request=None,
) -> dict:
    _require_perm(actor, "can_assign_budget_ledgers")
    _ensure_domain_admin_access(actor, bu.domain)

    ensure_ledger_a_for_bu(bu, actor=actor)
    cfg = get_or_create_bu_config(bu)
    cfg = BusinessUnitConfig.objects.select_for_update().get(pk=cfg.pk)
    prev = {
        "primary_budget_ledger": cfg.primary_budget_ledger,
        "purchase_commitment_ledger": cfg.purchase_commitment_ledger,
        "expected_revenue_ledger": cfg.expected_revenue_ledger,
    }

    p_book = _resolve_active_budget_book_for_assignment(bu, primary_budget, "primary_budget_ledger")
    pc_book = _resolve_active_budget_book_for_assignment(bu, purchase_commitment, "purchase_commitment_ledger")
    er_book = _resolve_active_budget_book_for_assignment(bu, expected_revenue, "expected_revenue_ledger")

    p_code = p_book.ledger_code if p_book else ""
    pc_code = pc_book.ledger_code if pc_book else ""
    er_code = er_book.ledger_code if er_book else ""

    if p_code:
        if pc_code == p_code:
            raise ValidationError(
                {"purchase_commitment_ledger": "Purchase Commitment Ledger must not match the Primary Budget Ledger."}
            )
        if er_code == p_code:
            raise ValidationError(
                {"expected_revenue_ledger": "Expected Revenue Ledger must not match the Primary Budget Ledger."}
            )

    cfg.primary_budget_ledger = p_code
    cfg.primary_budget_ledger_book = p_book
    cfg.purchase_commitment_ledger = pc_code
    cfg.purchase_commitment_ledger_book = pc_book
    cfg.expected_revenue_ledger = er_code
    cfg.expected_revenue_ledger_book = er_book
    cfg.full_clean()
    cfg.save()

    new_vals = {
        "primary_budget_ledger": cfg.primary_budget_ledger,
        "purchase_commitment_ledger": cfg.purchase_commitment_ledger,
        "expected_revenue_ledger": cfg.expected_revenue_ledger,
    }
    record_bua_audit(
        entity_type=AuditEntityType.BUSINESS_UNIT,
        entity_id=str(bu.id),
        entity_code=bu.code,
        action_code="LEDGER_ASSIGNMENTS_UPDATED",
        action_description=f"Updated Budget Ledger Assignments on BU {bu.code}",
        operator=actor,
        domain=bu.domain,
        previous_values=prev,
        new_values=new_vals,
        comment=comment or "Updated Business Unit Ledger Assignments",
        request=request,
        central_event=AuditEvent.LEDGER_ASSIGNMENTS_UPDATED,
        group_code_snapshot=bu.group.code,
        target_bu_code=bu.code,
    )
    return get_bu_ledger_assignments(bu=bu, user=actor)


# ── Report Models (Part E) ───────────────────────────────────────────────────


def list_report_models_context(*, domain: Domain, bu: BusinessUnit | None = None, user) -> dict:
    _require_perm(user, "can_view_ledger_books")
    models_qs = ReportModel.objects.filter(domain=domain).order_by("code")
    links_by_model = {}
    if bu is not None:
        if bu.domain_id != domain.id:
            raise PermissionDenied("Business unit belongs to another Domain.")
        links_by_model = {
            link.report_model_id: link
            for link in BusinessUnitReportModel.objects.filter(business_unit=bu).select_related("report_model")
        }

    items = []
    for rm in models_qs:
        link = links_by_model.get(rm.id)
        items.append(
            {
                "id": str(rm.id),
                "code": rm.code,
                "name": rm.name,
                "description": rm.description,
                "report_category": rm.report_category,
                "report_category_display": rm.get_report_category_display(),
                "definition_json": rm.definition_json,
                "is_active": rm.is_active,
                "attached_to_bu": link is not None,
                "bu_enabled": bool(link and link.is_enabled and rm.is_active),
                "bu_is_default": bool(link and link.is_default),
                "updated_at": rm.updated_at.isoformat(),
            }
        )
    return {
        "domain_id": str(domain.id),
        "business_unit_id": str(bu.id) if bu else None,
        "business_unit_code": bu.code if bu else None,
        "results": items,
    }


@transaction.atomic
def save_report_model(
    *,
    domain: Domain,
    data: dict,
    instance: ReportModel | None = None,
    actor,
    request=None,
) -> ReportModel:
    _require_perm(actor, "can_manage_report_models")
    _ensure_domain_admin_access(actor, domain)

    if instance is None:
        rm = ReportModel(organization=domain.organization, domain=domain, created_by=actor)
        prev = {}
        is_create = True
    else:
        if instance.domain_id != domain.id:
            raise PermissionDenied("Report Model belongs to another Domain.")
        rm = ReportModel.objects.select_for_update().get(pk=instance.pk)
        prev = {"code": rm.code, "name": rm.name, "report_category": rm.report_category, "is_active": rm.is_active}
        is_create = False

    if "code" in data:
        code = (data["code"] or "").strip().upper()
        if ReportModel.objects.filter(domain=domain, code=code).exclude(pk=rm.pk).exists():
            raise ConflictError(f"Report Model code '{code}' already exists in this Domain.")
        rm.code = code
    for fld in ("name", "description", "report_category", "definition_json", "is_active"):
        if fld in data:
            setattr(rm, fld, data[fld])

    rm.full_clean()
    rm.save()

    record_bua_audit(
        entity_type=AuditEntityType.REPORT_MODEL,
        entity_id=str(rm.id),
        entity_code=rm.code,
        action_code="CREATE_REPORT_MODEL" if is_create else "AMEND_REPORT_MODEL",
        action_description=f"{'Created' if is_create else 'Updated'} Report Model {rm.code} ({rm.name})",
        operator=actor,
        domain=domain,
        previous_values=prev,
        new_values={"code": rm.code, "name": rm.name, "report_category": rm.report_category, "is_active": rm.is_active},
        request=request,
        central_event=AuditEvent.REPORT_MODEL_SAVED,
    )
    return rm


@transaction.atomic
def set_bu_report_model_attachment(
    *,
    bu: BusinessUnit,
    report_model: ReportModel,
    attach: bool = True,
    is_enabled: bool = True,
    is_default: bool = False,
    actor,
    request=None,
) -> dict:
    _require_perm(actor, "can_manage_report_models")
    _ensure_domain_admin_access(actor, bu.domain)
    if report_model.domain_id != bu.domain_id:
        raise PermissionDenied("Report Model belongs to another Domain.")

    if not attach:
        BusinessUnitReportModel.objects.filter(business_unit=bu, report_model=report_model).delete()
        action = "DETACHED"
    else:
        if is_default:
            BusinessUnitReportModel.objects.filter(business_unit=bu).update(is_default=False)
        link, _ = BusinessUnitReportModel.objects.update_or_create(
            business_unit=bu,
            report_model=report_model,
            defaults={
                "is_enabled": bool(is_enabled),
                "is_default": bool(is_default and is_enabled),
                "assigned_by": actor,
            },
        )
        action = "ENABLED" if link.is_enabled else "DISABLED"

    record_bua_audit(
        entity_type=AuditEntityType.REPORT_MODEL,
        entity_id=str(report_model.id),
        entity_code=f"{bu.code}:{report_model.code}",
        action_code=f"BU_REPORT_MODEL_{action}",
        action_description=f"Report Model {report_model.code} {action.lower()} on BU {bu.code}",
        operator=actor,
        domain=bu.domain,
        request=request,
        central_event=AuditEvent.REPORT_MODEL_SAVED,
        target_bu_code=bu.code,
    )
    return list_report_models_context(domain=bu.domain, bu=bu, user=actor)


def assert_bu_report_model_ready(bu: BusinessUnit, report_model_code: str | None = None) -> None:
    """Reusable guard for future Reporting endpoints validating BU report model prerequisites."""
    qs = BusinessUnitReportModel.objects.filter(
        business_unit=bu,
        is_enabled=True,
        report_model__is_active=True,
    )
    if report_model_code:
        if not qs.filter(report_model__code__iexact=report_model_code.strip()).exists():
            raise ValidationError(
                {"report_model": f"Report Model '{report_model_code}' is not configured and enabled for Business Unit '{bu.code}'."}
            )
    elif not qs.exists():
        raise ValidationError(
            {"report_model": f"Business Unit '{bu.code}' has no enabled Report Models configured."}
        )


# ── Conditional PK1 Filter Data Dictionary Regeneration (Part F) ─────────────


def is_pk1_component_installed() -> bool:
    return bool(getattr(settings, "PK1_COMPONENT_INSTALLED", False))


def get_filter_dictionary_state(*, bu: BusinessUnit, user) -> dict:
    _require_perm(user, "can_view_setup_readiness")
    installed = is_pk1_component_installed()
    state = FilterDictionaryState.objects.filter(business_unit=bu).select_related("last_regenerated_by").first()
    if not installed:
        return {
            "business_unit_id": str(bu.id),
            "business_unit_code": bu.code,
            "component_installed": False,
            "mandatory": False,
            "status": FilterDictionaryStatus.NOT_APPLICABLE,
            "status_display": "Not Applicable (PK1 component not installed)",
            "last_regenerated_at": state.last_regenerated_at.isoformat() if state and state.last_regenerated_at else None,
            "last_regenerated_by": state.last_regenerated_by.email if state and state.last_regenerated_by else None,
            "error_message": "",
            "attempt_count": state.attempt_count if state else 0,
        }

    if state is None:
        state = FilterDictionaryState.objects.create(
            organization=bu.domain.organization,
            domain=bu.domain,
            business_unit=bu,
            status=FilterDictionaryStatus.PENDING,
        )
    return {
        "business_unit_id": str(bu.id),
        "business_unit_code": bu.code,
        "component_installed": True,
        "mandatory": True,
        "status": state.status,
        "status_display": state.get_status_display(),
        "last_regenerated_at": state.last_regenerated_at.isoformat() if state.last_regenerated_at else None,
        "last_regenerated_by": state.last_regenerated_by.email if state.last_regenerated_by else None,
        "error_message": state.error_message,
        "attempt_count": state.attempt_count,
    }


@transaction.atomic
def regenerate_filter_dictionary(*, bu: BusinessUnit, simulate_failure: bool = False, actor, request=None) -> dict:
    _require_perm(actor, "can_regenerate_filter_dictionary")
    _ensure_domain_admin_access(actor, bu.domain)

    if not is_pk1_component_installed():
        raise ValidationError(
            {"component": "Filter Data Dictionary Regeneration is unavailable because the PK1 component is not installed."}
        )

    state, _ = FilterDictionaryState.objects.select_for_update().get_or_create(
        business_unit=bu,
        defaults={
            "organization": bu.domain.organization,
            "domain": bu.domain,
            "status": FilterDictionaryStatus.PENDING,
        },
    )
    state.status = FilterDictionaryStatus.IN_PROGRESS
    state.attempt_count += 1
    state.save(update_fields=["status", "attempt_count", "updated_at"])

    if simulate_failure:
        state.status = FilterDictionaryStatus.FAILED
        state.error_message = "Simulated PK1 Filter Data Dictionary compilation failure."
        state.save(update_fields=["status", "error_message", "updated_at"])
        record_bua_audit(
            entity_type=AuditEntityType.FILTER_DICTIONARY,
            entity_id=str(state.id),
            entity_code=bu.code,
            action_code="FILTER_DICT_REGEN_FAILED",
            action_description=f"Filter Data Dictionary regeneration failed on BU {bu.code}",
            operator=actor,
            domain=bu.domain,
            new_values={"status": state.status, "error_message": state.error_message},
            request=request,
            central_event=AuditEvent.FILTER_DICT_REGENERATED,
            target_bu_code=bu.code,
        )
        return get_filter_dictionary_state(bu=bu, user=actor)

    state.status = FilterDictionaryStatus.COMPLETED
    state.last_regenerated_at = timezone.now()
    state.last_regenerated_by = actor
    state.error_message = ""
    state.save()

    record_bua_audit(
        entity_type=AuditEntityType.FILTER_DICTIONARY,
        entity_id=str(state.id),
        entity_code=bu.code,
        action_code="FILTER_DICT_REGENERATED",
        action_description=f"Regenerated PK1 Filter Data Dictionary on BU {bu.code} (attempt #{state.attempt_count})",
        operator=actor,
        domain=bu.domain,
        new_values={"status": state.status, "attempt_count": state.attempt_count},
        request=request,
        central_event=AuditEvent.FILTER_DICT_REGENERATED,
        target_bu_code=bu.code,
    )
    return get_filter_dictionary_state(bu=bu, user=actor)
