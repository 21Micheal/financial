"""
financial_system/function_registry.py

Central ERP Function Registry — Single Source of Truth for:
  - Canonical module/navigation placement (zero duplicated ERP functions across BUA, GL, Reporting)
  - Unique SunSystems-inspired short lookup codes (BUA, BUS, LGA, LGB, BGL, LES, RMD, FDD, etc.)
  - Future global function search by function name, lookup code, or search aliases
  - Permission-filtered navigation resolution and contextual Business Unit deep-linking
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from bua.permissions import user_capability_map


@dataclass(frozen=True)
class ERPFunctionDef:
    function_id: str
    name: str
    lookup_code: str
    aliases: tuple[str, ...]
    module: str
    navigation_group: str
    canonical_route: str
    required_permissions: tuple[str, ...]
    requires_bu_context: bool = False
    is_active: bool = True
    description: str = ""
    show_in_sidebar: bool = True


ERP_FUNCTIONS: tuple[ERPFunctionDef, ...] = (
    # ── Business Unit Administration ─────────────────────────────────────────
    ERPFunctionDef(
        function_id="bua.directory",
        name="Business Unit Administration",
        lookup_code="BUA",
        aliases=("Business Unit List", "Domains", "Groups", "BU Directory"),
        module="Business Unit Administration",
        navigation_group="Business Unit Administration > Core",
        canonical_route="/bua",
        required_permissions=("can_view_dashboard",),
        requires_bu_context=False,
        description="Manage Organization Domains, Business Unit Groups, Business Units, and Lifecycles.",
    ),
    ERPFunctionDef(
        function_id="bua.setup",
        name="Business Unit Setup",
        lookup_code="BUS",
        aliases=("Business Unit Configuration", "Setup Readiness", "Setup Checklist"),
        module="Business Unit Administration",
        navigation_group="Business Unit Administration > Business Unit Setup",
        canonical_route="/bua/units/{business_unit_id}/setup",
        required_permissions=("can_view_setup_readiness",),
        requires_bu_context=True,
        description="Configure Header, General Entries, Currency Values 1-5, Memo, Data Access, and Readiness.",
        show_in_sidebar=False,
    ),
    ERPFunctionDef(
        function_id="bua.ledger_assignments",
        name="Ledger Assignments",
        lookup_code="LGA",
        aliases=("Budget Ledger Assignments", "Primary Budget Ledger", "Purchase Commitment Ledger", "Expected Revenue Ledger"),
        module="Business Unit Administration",
        navigation_group="Business Unit Administration > Business Unit Setup > Ledger Assignments",
        canonical_route="/bua/units/{business_unit_id}/setup?tab=ledger_assignments",
        required_permissions=("can_view_setup_readiness",),
        requires_bu_context=True,
        description="Assign active Budget Ledgers (B-K) as Primary Budget, Purchase Commitment, and Expected Revenue ledgers.",
        show_in_sidebar=False,
    ),
    ERPFunctionDef(
        function_id="bua.name_and_addresses",
        name="Business Unit Name & Addresses",
        lookup_code="BUN",
        aliases=("Business Unit Name", "Business Unit Addresses", "BUAS", "Default Invoice Address"),
        module="Business Unit Administration",
        navigation_group="Business Unit Administration > Business Unit Setup > Header & Addresses",
        canonical_route="/bua/units/{business_unit_id}/setup?tab=header",
        required_permissions=("can_view_dashboard",),
        requires_bu_context=True,
        description="Maintain Business Unit Name (BUN), Lookup Code, Primary Address (0000000000), and Default Invoice Address.",
        show_in_sidebar=False,
    ),
    ERPFunctionDef(
        function_id="bua.jobs",
        name="BUA Operation Jobs",
        lookup_code="BUJ",
        aliases=("Operation Jobs", "Background Jobs", "Processing Monitor"),
        module="Business Unit Administration",
        navigation_group="Business Unit Administration > Operations",
        canonical_route="/bua?view=jobs",
        required_permissions=("can_view_jobs",),
        requires_bu_context=False,
        description="Monitor asynchronous BUA operations and re-run eligible maintenance jobs.",
    ),
    ERPFunctionDef(
        function_id="bua.history",
        name="BUA History & Audit Trail",
        lookup_code="BUH",
        aliases=("Audit History", "BUA History", "Audit Logs"),
        module="Business Unit Administration",
        navigation_group="Business Unit Administration > Operations",
        canonical_route="/bua?view=audit",
        required_permissions=("can_view_bua_history",),
        requires_bu_context=False,
        description="Search immutable BUA configuration, lifecycle, deletion, and ledger audit trails.",
    ),

    # ── General Ledger > Setup ───────────────────────────────────────────────
    ERPFunctionDef(
        function_id="gl.setup.ledger_books",
        name="Ledger Books",
        lookup_code="LGB",
        aliases=("Multi-Ledger Administration", "Ledger Books", "Create Budget Ledger", "Multi Ledger"),
        module="General Ledger",
        navigation_group="General Ledger > Setup > Ledger Books",
        canonical_route="/gl/setup/ledger-books",
        required_permissions=("can_view_ledger_books",),
        requires_bu_context=True,
        description="View Actual Ledger A and manage optional Budget Ledgers B-K for a Business Unit.",
    ),
    ERPFunctionDef(
        function_id="gl.setup.budget_labels",
        name="Budget Labels",
        lookup_code="BGL",
        aliases=("Budget Ledger Labels", "Ledger Budget Labels", "Budget Definitions"),
        module="General Ledger",
        navigation_group="General Ledger > Setup > Budget Labels",
        canonical_route="/gl/setup/budget-labels",
        required_permissions=("can_view_ledger_books",),
        requires_bu_context=True,
        description="Create, amend, and assign meaningful Budget Labels to active Budget Ledgers B-K.",
    ),
    ERPFunctionDef(
        function_id="gl.setup.ledger_setup",
        name="Ledger Setup",
        lookup_code="LES",
        aliases=("Ledger Configuration", "Ledger Processing Rules", "Ledger Controls"),
        module="General Ledger",
        navigation_group="General Ledger > Setup > Ledger Setup",
        canonical_route="/gl/setup/ledger-setup",
        required_permissions=("can_view_ledger_books",),
        requires_bu_context=True,
        description="Configure Business-Unit-wide and ledger-specific posting controls and period restrictions.",
    ),

    # ── General Ledger > Core Operations ─────────────────────────────────────
    ERPFunctionDef(
        function_id="gl.dashboard",
        name="General Ledger Overview",
        lookup_code="GLD",
        aliases=("GL Dashboard", "General Ledger Dashboard"),
        module="General Ledger",
        navigation_group="General Ledger > Overview",
        canonical_route="/gl",
        required_permissions=("can_view_ledger_books",),
        requires_bu_context=False,
        description="General Ledger workspace overview.",
    ),
    ERPFunctionDef(
        function_id="gl.accounts",
        name="Chart of Accounts",
        lookup_code="COA",
        aliases=("Chart of Accounts", "Accounts", "CA"),
        module="General Ledger",
        navigation_group="General Ledger > Master Data",
        canonical_route="/gl/accounts",
        required_permissions=("can_view_ledger_books",),
        requires_bu_context=True,
        description="Chart of Accounts directory (foundation pending Phase 8).",
    ),
    ERPFunctionDef(
        function_id="gl.journals",
        name="Journal Entries",
        lookup_code="JNT",
        aliases=("Ledger Entry", "LEN", "Journal Entry", "Ledger Import"),
        module="General Ledger",
        navigation_group="General Ledger > Processing",
        canonical_route="/gl/journals",
        required_permissions=("can_view_ledger_books",),
        requires_bu_context=True,
        description="Ledger Journal Entry foundation backed by shared ledger_transactions.",
    ),

    # ── Reporting > Setup ────────────────────────────────────────────────────
    ERPFunctionDef(
        function_id="reporting.setup.report_models",
        name="Report Models",
        lookup_code="RMD",
        aliases=("Report Model Setup", "Financial Report Models", "Reporting Models"),
        module="Reporting",
        navigation_group="Reporting > Setup > Report Models",
        canonical_route="/reporting/setup/report-models",
        required_permissions=("can_view_dashboard",),
        requires_bu_context=True,
        description="Create, configure, and attach mandatory Report Models to Business Units.",
    ),
    ERPFunctionDef(
        function_id="reporting.setup.filter_dictionary",
        name="Filter Data Dictionary Regeneration",
        lookup_code="FDD",
        aliases=("Filter Dictionary", "PK1 Regeneration", "Data Dictionary Regeneration"),
        module="Reporting",
        navigation_group="Reporting > Setup > Filter Dictionary",
        canonical_route="/reporting/setup/report-models?panel=filter-dictionary",
        required_permissions=("can_view_dashboard",),
        requires_bu_context=True,
        description="Conditional PK1 Filter Data Dictionary Regeneration status and execution.",
        show_in_sidebar=False,
    ),
)


def _user_has_permissions(caps: dict[str, bool], required: tuple[str, ...]) -> bool:
    return all(bool(caps.get(perm)) for perm in required)


def _match_score(fn: ERPFunctionDef, q: str) -> int | None:
    """Rank search specificity: exact code/name/alias first, never matching prose descriptions."""
    code = fn.lookup_code.lower()
    fn_id = fn.function_id.lower()
    name = fn.name.lower()
    aliases = [a.lower() for a in fn.aliases]

    if code == q or fn_id == q:
        return 0
    if name == q or any(a == q for a in aliases):
        return 1
    if code.startswith(q):
        return 2
    if name.startswith(q) or any(a.startswith(q) for a in aliases):
        return 3
    words = [w for text in (name, *aliases) for w in text.replace("-", " ").replace("&", " ").split()]
    if any(w.startswith(q) for w in words):
        return 4
    if q in name or any(q in a for a in aliases):
        return 5
    return None


def list_authorized_functions(user, *, query: str = "", module: str = "", include_inactive: bool = False) -> list[dict]:
    """Return canonical ERP functions accessible to `user`, ranked with exact matches first."""
    caps = user_capability_map(user)
    q = (query or "").strip().lower()
    mod = (module or "").strip().lower()

    scored_results: list[tuple[int, int, dict]] = []
    seen_codes: set[str] = set()
    for idx, fn in enumerate(ERP_FUNCTIONS):
        if fn.lookup_code in seen_codes:
            continue
        seen_codes.add(fn.lookup_code)
        if not include_inactive and not fn.is_active:
            continue
        if not _user_has_permissions(caps, fn.required_permissions):
            continue
        if mod and fn.module.lower() != mod:
            continue
        score = 0
        if q:
            matched_score = _match_score(fn, q)
            if matched_score is None:
                continue
            score = matched_score
        item = asdict(fn)
        item["aliases"] = list(fn.aliases)
        item["required_permissions"] = list(fn.required_permissions)
        scored_results.append((score, idx, item))

    if q:
        scored_results.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in scored_results]


def resolve_function_lookup(user, code_or_name: str) -> dict | None:
    """Resolve an exact lookup code, alias, or name to one canonical authorized ERP function."""
    needle = (code_or_name or "").strip().lower()
    if not needle:
        return None
    authorized = list_authorized_functions(user)
    for fn in authorized:
        if fn["lookup_code"].lower() == needle or fn["function_id"].lower() == needle:
            return fn
    for fn in authorized:
        if fn["name"].lower() == needle or any(a.lower() == needle for a in fn["aliases"]):
            return fn
    return None
