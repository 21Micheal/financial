"""
ledger/readiness.py

Phase 7 Setup Completion & Operational Readiness Engine (Part H):
  - Evaluates all 15 Setup Checklist Tasks (NOT_STARTED, IN_PROGRESS, COMPLETED, OPTIONAL, BLOCKED, FAILED)
  - Computes all 7 Readiness Domain Indicators (Business Unit, Financial, Ledger, Budget, Reporting, Address, Integration)
  - Computes validated Overall Operational Readiness (never trusting saved form status blindly)
  - Attaches canonical ERP Function Registry lookup codes & contextual routes for navigation
"""
from __future__ import annotations

from bua.models import (
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitNameConfig,
    ConnectionStatus,
    CurrencyPeriodRate,
    CurrencyDailyRate,
    SetupStatus,
)
from bua.services import get_or_create_bu_config
from bua.services_currency import validate_currency_readiness

from .models import (
    BusinessUnitReportModel,
    FilterDictionaryStatus,
    LedgerBook,
    LedgerBookStatus,
    LedgerSetup,
    LedgerType,
)
from .services import ensure_ledger_a_for_bu, get_filter_dictionary_state


def _task(
    *,
    key: str,
    title: str,
    requirement: str,  # MANDATORY | CONDITIONAL | OPTIONAL
    status: str,       # NOT_STARTED | IN_PROGRESS | COMPLETED | OPTIONAL | BLOCKED | FAILED
    detail: str,
    function_code: str,
    canonical_route: str,
) -> dict:
    return {
        "key": key,
        "title": title,
        "requirement": requirement,
        "status": status,
        "detail": detail,
        "function_code": function_code,
        "canonical_route": canonical_route,
    }


def _aggregate_domain(name: str, tasks: list[dict], *, has_errors: bool = False) -> dict:
    if has_errors or any(t["status"] in ("BLOCKED", "FAILED") for t in tasks):
        status = "BLOCKED"
    elif any(t["status"] == "IN_PROGRESS" for t in tasks):
        status = "IN_PROGRESS"
    elif any(t["status"] == "NOT_STARTED" and t["requirement"] != "OPTIONAL" for t in tasks):
        status = "IN_PROGRESS" if any(t["status"] == "COMPLETED" for t in tasks) else "NOT_STARTED"
    elif all(t["status"] in ("COMPLETED", "OPTIONAL") for t in tasks):
        if any(t["status"] == "COMPLETED" for t in tasks):
            status = "COMPLETED"
        else:
            status = "OPTIONAL"
    else:
        status = "IN_PROGRESS"
    return {"name": name, "status": status}


def compute_bu_setup_readiness(*, bu: BusinessUnit, user) -> dict:
    ensure_ledger_a_for_bu(bu, actor=user)
    cfg = get_or_create_bu_config(bu)
    bu_id = str(bu.id)

    setup_route = f"/bua/units/{bu_id}/setup"
    books_route = f"/gl/setup/ledger-books?business_unit_id={bu_id}"
    labels_route = f"/gl/setup/budget-labels?business_unit_id={bu_id}"
    ledger_setup_route = f"/gl/setup/ledger-setup?business_unit_id={bu_id}"
    report_models_route = f"/reporting/setup/report-models?business_unit_id={bu_id}"
    filter_dict_route = f"/reporting/setup/report-models?business_unit_id={bu_id}&panel=filter-dictionary"

    # 1. Business Unit Creation
    t_creation = _task(
        key="bu_creation",
        title="Business Unit Creation",
        requirement="MANDATORY",
        status="COMPLETED",
        detail=f"Business unit '{bu.code}' created in {bu.group.name} ({bu.group.get_group_type_display()}).",
        function_code="BUA",
        canonical_route="/bua",
    )

    # 2. General Business Unit Setup
    general_configured = bool(cfg.pivot_currency in (1, 2, 3) and cfg.max_periods >= 1)
    t_general = _task(
        key="general_setup",
        title="General Business Unit Setup",
        requirement="MANDATORY",
        status="COMPLETED" if general_configured and bu.setup_status == SetupStatus.READY else "IN_PROGRESS",
        detail=(
            f"Pivot Value {cfg.pivot_currency}, {cfg.effective_max_periods} accounting period(s), "
            f"Setup status: {bu.get_setup_status_display()}."
        ),
        function_code="BUS",
        canonical_route=f"{setup_route}?tab=general",
    )

    # 3. Base Currency Configuration & 4. Currency Conversion
    ccy_issues = validate_currency_readiness(bu, cfg)
    has_v1 = bool(cfg.v1_currency_code)
    t_base_ccy = _task(
        key="base_currency",
        title="Base Currency Configuration",
        requirement="MANDATORY",
        status="COMPLETED" if has_v1 and not any("Value 1" in x for x in ccy_issues) else ("BLOCKED" if ccy_issues else "NOT_STARTED"),
        detail=(
            f"Value 1 currency set to {cfg.v1_currency_code}."
            if has_v1
            else "Base Currency (Value 1) code is mandatory."
        ),
        function_code="BUS",
        canonical_route=f"{setup_route}?tab=value1",
    )

    needs_multi_ccy = bool(
        cfg.v2_post_rule != "UNDEFINED"
        or cfg.v3_value_type != "NOT_DEFINED"
        or cfg.v4_enabled
        or cfg.v5_enabled
    )
    has_rates = (
        CurrencyPeriodRate.objects.filter(domain=bu.domain, is_active=True).exists()
        or CurrencyDailyRate.objects.filter(domain=bu.domain, is_active=True).exists()
    )
    if ccy_issues:
        conv_status = "BLOCKED"
        conv_detail = "; ".join(ccy_issues)
    elif not needs_multi_ccy:
        conv_status = "COMPLETED"
        conv_detail = "Single base currency configured (no additional conversion rates required)."
    elif has_rates:
        conv_status = "COMPLETED"
        conv_detail = "Multi-currency rules and domain exchange rates configured."
    else:
        conv_status = "NOT_STARTED"
        conv_detail = "Multi-currency configured, but active Period or Daily conversion rates are missing in Domain."
    t_ccy_conv = _task(
        key="currency_conversion",
        title="Currency Conversion Configuration",
        requirement="CONDITIONAL",
        status=conv_status,
        detail=conv_detail,
        function_code="BUS",
        canonical_route=f"{setup_route}?tab=value2",
    )

    # 5. Ledger A & 6. Ledger Setup
    books = list(LedgerBook.objects.filter(business_unit=bu).select_related("budget_label").order_by("ledger_code"))
    books_by_code = {b.ledger_code: b for b in books}
    ledger_a = books_by_code.get("A")
    t_ledger_a = _task(
        key="ledger_a",
        title="Ledger A Creation",
        requirement="MANDATORY",
        status="COMPLETED" if ledger_a and ledger_a.status == LedgerBookStatus.ACTIVE else "BLOCKED",
        detail=f"Ledger A ({ledger_a.ledger_name}) is Active." if ledger_a else "Mandatory Ledger A missing.",
        function_code="LGB",
        canonical_route=books_route,
    )

    bu_default_setup = LedgerSetup.objects.filter(business_unit=bu, ledger_book__isnull=True).first()
    t_ledger_setup = _task(
        key="ledger_setup",
        title="Ledger Setup",
        requirement="MANDATORY",
        status="COMPLETED" if (bu_default_setup and bu_default_setup.is_configured) else "NOT_STARTED",
        detail=(
            f"Posting Control: {bu_default_setup.get_posting_control_display()}, Period Mode: {bu_default_setup.get_period_restriction_mode_display()}."
            if bu_default_setup and bu_default_setup.is_configured
            else "Review and save BU-wide Ledger Setup processing controls."
        ),
        function_code="LES",
        canonical_route=ledger_setup_route,
    )

    # 7. Report Models
    enabled_rm_count = BusinessUnitReportModel.objects.filter(
        business_unit=bu, is_enabled=True, report_model__is_active=True
    ).count()
    t_report_models = _task(
        key="report_models",
        title="Report Models",
        requirement="MANDATORY",
        status="COMPLETED" if enabled_rm_count > 0 else "NOT_STARTED",
        detail=(
            f"{enabled_rm_count} active Report Model(s) attached to Business Unit '{bu.code}'."
            if enabled_rm_count > 0
            else "Attach and enable at least one Report Model before financial reporting can run."
        ),
        function_code="RMD",
        canonical_route=report_models_route,
    )

    # 8. Business Unit Name & Address + 9. Default Invoice Address
    bun = BusinessUnitNameConfig.objects.filter(business_unit=bu).first()
    addr_links = {
        lnk.designation: lnk
        for lnk in BusinessUnitAddressLink.objects.filter(business_unit=bu).select_related("address")
    }
    primary_link = addr_links.get("PRIMARY")
    has_primary_addr = bool(primary_link and primary_link.address.is_active)
    has_bun = bool(bun and (bun.short_heading or bu.name))
    t_bun_addr = _task(
        key="bun_address",
        title="Business Unit Name and Address",
        requirement="MANDATORY",
        status="COMPLETED" if (has_bun and has_primary_addr) else ("IN_PROGRESS" if (has_bun or has_primary_addr) else "NOT_STARTED"),
        detail=(
            f"Primary address '{primary_link.address.address_code}' linked."
            if has_primary_addr
            else "Link an active Primary Business Unit Address (convention: 0000000000)."
        ),
        function_code="BUN",
        canonical_route=f"{setup_route}?tab=header",
    )

    invoice_link = addr_links.get("DEFAULT_INVOICE")
    has_invoice_addr = bool((invoice_link and invoice_link.address.is_active) or (bun and bun.invoice_address_id))
    t_invoice_addr = _task(
        key="invoice_address",
        title="Default Invoice Address",
        requirement="CONDITIONAL",
        status="COMPLETED" if has_invoice_addr else "NOT_STARTED",
        detail=(
            f"Default invoice address '{invoice_link.address.address_code}' configured."
            if invoice_link
            else ("Invoice address configured on BUN." if has_invoice_addr else "Assign a Default Invoice Address if invoicing is enabled.")
        ),
        function_code="BUN",
        canonical_route=f"{setup_route}?tab=header",
    )

    # 10. Conditional Filter Data Dictionary Regeneration
    fdict = get_filter_dictionary_state(bu=bu, user=user)
    if not fdict["component_installed"]:
        fdict_status = "OPTIONAL"
        fdict_req = "OPTIONAL"
        fdict_detail = "Not Applicable — PK1 component is not installed."
    elif fdict["status"] == FilterDictionaryStatus.COMPLETED:
        fdict_status = "COMPLETED"
        fdict_req = "CONDITIONAL"
        fdict_detail = f"Regenerated ({fdict['attempt_count']} run(s))."
    elif fdict["status"] == FilterDictionaryStatus.FAILED:
        fdict_status = "FAILED"
        fdict_req = "CONDITIONAL"
        fdict_detail = fdict["error_message"] or "Last regeneration failed; retry required."
    elif fdict["status"] == FilterDictionaryStatus.IN_PROGRESS:
        fdict_status = "IN_PROGRESS"
        fdict_req = "CONDITIONAL"
        fdict_detail = "Filter dictionary regeneration in progress."
    else:
        fdict_status = "NOT_STARTED"
        fdict_req = "CONDITIONAL"
        fdict_detail = "PK1 attached: run Filter Data Dictionary Regeneration."

    t_filter_dict = _task(
        key="filter_dictionary",
        title="Filter Data Dictionary Regeneration",
        requirement=fdict_req,
        status=fdict_status,
        detail=fdict_detail,
        function_code="FDD",
        canonical_route=filter_dict_route,
    )

    # 11. Budget Labels & 12. Additional Budget Ledgers B-K
    budget_books = [b for b in books if b.ledger_type == LedgerType.BUDGET]
    active_budget_books = [b for b in budget_books if b.status == LedgerBookStatus.ACTIVE]
    unlabeled_books = [b.ledger_code for b in active_budget_books if not hasattr(b, "budget_label")]

    t_extra_ledgers = _task(
        key="budget_ledgers",
        title="Additional Budget Ledgers B–K",
        requirement="OPTIONAL",
        status="COMPLETED" if active_budget_books else "OPTIONAL",
        detail=(
            f"{len(active_budget_books)} active Budget Ledger(s): {', '.join(b.ledger_code for b in active_budget_books)}."
            if active_budget_books
            else "Optional — create Budget Ledgers B–K only when budgeting/commitments are required."
        ),
        function_code="LGB",
        canonical_route=books_route,
    )

    if not active_budget_books:
        lbl_status = "OPTIONAL"
        lbl_detail = "Optional — create a Budget Ledger (B-K) first before assigning Budget Labels."
    elif unlabeled_books:
        lbl_status = "IN_PROGRESS" if len(unlabeled_books) < len(active_budget_books) else "NOT_STARTED"
        lbl_detail = f"Missing Budget Labels on active ledger(s): {', '.join(unlabeled_books)}."
    else:
        lbl_status = "COMPLETED"
        lbl_detail = f"All {len(active_budget_books)} active Budget Ledger(s) have Budget Labels."

    t_budget_labels = _task(
        key="budget_labels",
        title="Budget Labels",
        requirement="CONDITIONAL",
        status=lbl_status,
        detail=lbl_detail,
        function_code="BGL",
        canonical_route=labels_route,
    )

    # 13-15. Budget Ledger Assignments
    def _eval_assignment_task(key: str, title: str, code: str) -> dict:
        if not code:
            return _task(
                key=key,
                title=title,
                requirement="OPTIONAL",
                status="OPTIONAL",
                detail="Not assigned (optional unless required by module controls).",
                function_code="LGA",
                canonical_route=f"{setup_route}?tab=ledger_assignments",
            )
        bk = books_by_code.get(code)
        if bk is None:
            return _task(
                key=key,
                title=title,
                requirement="CONDITIONAL",
                status="BLOCKED",
                detail=f"Assigned code '{code}' does not have an existing LedgerBook record in '{bu.code}'.",
                function_code="LGA",
                canonical_route=f"{setup_route}?tab=ledger_assignments",
            )
        if bk.status != LedgerBookStatus.ACTIVE:
            return _task(
                key=key,
                title=title,
                requirement="CONDITIONAL",
                status="BLOCKED",
                detail=f"Assigned Ledger '{code}' is Inactive.",
                function_code="LGA",
                canonical_route=f"{setup_route}?tab=ledger_assignments",
            )
        lbl = getattr(bk, "budget_label", None)
        lbl_note = f" ({lbl.label_name})" if lbl else ""
        return _task(
            key=key,
            title=title,
            requirement="CONDITIONAL",
            status="COMPLETED",
            detail=f"Assigned to active Ledger {code}{lbl_note}.",
            function_code="LGA",
            canonical_route=f"{setup_route}?tab=ledger_assignments",
        )

    t_primary_assign = _eval_assignment_task("primary_budget_assignment", "Primary Budget Ledger Assignment", cfg.primary_budget_ledger)
    t_pc_assign = _eval_assignment_task("purchase_commitment_assignment", "Purchase Commitment Ledger Assignment", cfg.purchase_commitment_ledger)
    t_er_assign = _eval_assignment_task("expected_revenue_assignment", "Expected Revenue Ledger Assignment", cfg.expected_revenue_ledger)

    tasks = [
        t_creation,
        t_general,
        t_base_ccy,
        t_ccy_conv,
        t_ledger_a,
        t_ledger_setup,
        t_report_models,
        t_bun_addr,
        t_invoice_addr,
        t_filter_dict,
        t_budget_labels,
        t_extra_ledgers,
        t_primary_assign,
        t_pc_assign,
        t_er_assign,
    ]

    domains = {
        "business_unit_configuration": _aggregate_domain("Business Unit Configuration", [t_creation, t_general]),
        "financial_configuration": _aggregate_domain("Financial Configuration", [t_base_ccy, t_ccy_conv], has_errors=bool(ccy_issues)),
        "ledger_configuration": _aggregate_domain("Ledger Configuration", [t_ledger_a, t_ledger_setup]),
        "budget_configuration": _aggregate_domain(
            "Budget Configuration", [t_extra_ledgers, t_budget_labels, t_primary_assign, t_pc_assign, t_er_assign]
        ),
        "reporting_configuration": _aggregate_domain("Reporting Configuration", [t_report_models]),
        "address_configuration": _aggregate_domain("Address Configuration", [t_bun_addr, t_invoice_addr]),
        "integration_configuration": {
            "name": "Integration Configuration",
            "status": (
                "FAILED"
                if fdict_status == "FAILED"
                else ("COMPLETED" if (bu.ssc_active or fdict_status == "COMPLETED") else "OPTIONAL")
            ),
        },
    }

    mandatory_outstanding = [
        t for t in tasks if t["requirement"] == "MANDATORY" and t["status"] != "COMPLETED"
    ]
    blocked_or_failed = [t for t in tasks if t["status"] in ("BLOCKED", "FAILED")]
    forms_saved = bu.setup_status == SetupStatus.READY
    operational_ready = (
        len(mandatory_outstanding) == 0
        and len(blocked_or_failed) == 0
        and bu.is_live_environment
        and not bu.sync_required
        and bu.connection_status == ConnectionStatus.ONLINE
    )
    configuration_ready = len(mandatory_outstanding) == 0 and len(blocked_or_failed) == 0

    return {
        "business_unit_id": bu_id,
        "business_unit_code": bu.code,
        "business_unit_name": bu.name,
        "declared_setup_status": bu.setup_status,
        "configuration_forms_saved": forms_saved,
        "configuration_ready": configuration_ready,
        "operational_ready": operational_ready,
        "connection_status": bu.connection_status,
        "sync_required": bu.sync_required,
        "pk1_component_installed": fdict["component_installed"],
        "summary_counts": {
            "total": len(tasks),
            "completed": sum(1 for t in tasks if t["status"] == "COMPLETED"),
            "in_progress": sum(1 for t in tasks if t["status"] == "IN_PROGRESS"),
            "not_started": sum(1 for t in tasks if t["status"] == "NOT_STARTED"),
            "optional": sum(1 for t in tasks if t["status"] == "OPTIONAL"),
            "blocked": sum(1 for t in tasks if t["status"] == "BLOCKED"),
            "failed": sum(1 for t in tasks if t["status"] == "FAILED"),
            "mandatory_outstanding": len(mandatory_outstanding),
        },
        "readiness_domains": domains,
        "tasks": tasks,
    }
