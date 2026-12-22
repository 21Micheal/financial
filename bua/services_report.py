"""
bua/services_report.py

Phase 8 — Business Unit Administration Report Engine:
  - Strictly scoped to the authenticated user's authorized Domain, Groups, and Business Units
    (enforcing tenant isolation, role rules, DataAccessGroup memberships, and direct grants)
  - Masks sensitive filesystem details (Payment Drive path) for non-administrative users
  - Produces structured JSON (Preview/Print), valid multi-page PDF (%PDF-1.4), and valid OOXML Excel (.xlsx)
    with zero external library dependencies
"""
from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

from django.core.exceptions import PermissionDenied
from django.db.models import Count, Prefetch
from django.utils import timezone

from audit.models import AuditEvent

from .models import (
    AuditEntityType,
    BusinessUnit,
    BusinessUnitConfig,
    BusinessUnitGroup,
    Domain,
    GroupType,
)
from .permissions import (
    is_bua_admin,
    is_platform_admin,
    scope_business_units_for_user,
    scope_domains_for_user,
    scope_groups_for_user,
    user_capability_map,
)
from .services import get_active_operator_counts, record_bua_audit


def build_bua_report_payload(
    *,
    user,
    organization_id=None,
    scope_type: str = "DOMAIN",
    group_id=None,
    business_unit_id=None,
    group_type: str = "",
    status_filter: str = "",
    request=None,
) -> dict:
    """Assemble authorized BUA Groups, Business Units, Setup, Currency, Multi-Ledger & Readiness report."""
    caps = user_capability_map(user)
    if not caps.get("can_generate_report"):
        raise PermissionDenied("You do not have permission to generate Business Unit Administration reports.")

    if organization_id and not is_platform_admin(user):
        if str(getattr(user, "organization_id", "")) != str(organization_id):
            raise PermissionDenied("Cross-organization report access is denied.")

    domains = scope_domains_for_user(user, organization_id=organization_id)
    domain = domains.first()
    if domain is None:
        raise PermissionDenied("No authorized organization Domain found.")

    norm_scope = (scope_type or "DOMAIN").strip().upper()
    if norm_scope not in {"DOMAIN", "GROUP", "BUSINESS_UNIT"}:
        norm_scope = "DOMAIN"

    groups_qs = scope_groups_for_user(user, domain=domain)
    units_qs = (
        scope_business_units_for_user(user, domain=domain)
        .select_related(
            "domain",
            "domain__organization",
            "group",
            "data_access_group",
            "bun_config",
            "config",
            "config__financial_calendar",
            "config__archive_to_bu",
        )
        .prefetch_related(
            "ledger_books__budget_label",
            "report_model_links__report_model",
        )
    )

    scope_label = f"Domain {domain.name} ({domain.code})"
    if norm_scope == "GROUP" and group_id:
        groups_qs = groups_qs.filter(id=group_id)
        units_qs = units_qs.filter(group_id=group_id)
        target_grp = groups_qs.first()
        if target_grp is None:
            raise PermissionDenied("You are not authorized to report on the selected Business Unit Group.")
        scope_label = f"Group {target_grp.code} — {target_grp.name}"
    elif norm_scope == "BUSINESS_UNIT" and business_unit_id:
        units_qs = units_qs.filter(id=business_unit_id)
        target_bu = units_qs.first()
        if target_bu is None:
            raise PermissionDenied("You are not authorized to report on the selected Business Unit.")
        groups_qs = groups_qs.filter(id=target_bu.group_id)
        scope_label = f"Business Unit {target_bu.code} — {target_bu.name}"

    if group_type in GroupType.values:
        groups_qs = groups_qs.filter(group_type=group_type)
        units_qs = units_qs.filter(group__group_type=group_type)
    if status_filter:
        groups_qs = groups_qs.filter(connection_status=status_filter)
        units_qs = units_qs.filter(connection_status=status_filter)

    groups = list(groups_qs.order_by("name", "code"))
    units = list(units_qs.order_by("group__name", "code", "name"))

    group_totals = {
        row["group_id"]: row["cnt"]
        for row in BusinessUnit.objects.filter(domain=domain).values("group_id").annotate(cnt=Count("id"))
    }
    dom_counts, grp_counts, bu_counts = get_active_operator_counts(
        domain_ids=[domain.id],
        group_ids=[g.id for g in groups],
        bu_ids=[u.id for u in units],
    )

    show_sensitive_paths = is_bua_admin(user)
    now = timezone.now()

    group_rows = [
        {
            "id": str(g.id),
            "code": g.code,
            "name": g.name,
            "group_type": g.group_type,
            "group_type_display": g.get_group_type_display(),
            "status": g.connection_status,
            "status_display": g.get_connection_status_display(),
            "authorized_unit_count": sum(1 for u in units if u.group_id == g.id),
            "total_unit_count": group_totals.get(g.id, 0),
            "max_business_units": 100,
            "sync_required": g.sync_required,
            "active_operators": grp_counts.get(g.id, 0),
            "ssc_active": g.ssc_active,
            "language_description": g.language_description,
            "last_action_code": g.last_action_code,
            "last_action_at": g.last_action_at.isoformat() if g.last_action_at else None,
        }
        for g in groups
    ]

    unit_rows = []
    for u in units:
        cfg: BusinessUnitConfig | None = getattr(u, "config", None)
        bun = getattr(u, "bun_config", None)
        books = sorted(list(u.ledger_books.all()), key=lambda b: b.ledger_code)
        active_ledgers = [b.ledger_code for b in books if b.status == "ACTIVE"]
        rm_codes = sorted(
            [
                lnk.report_model.code
                for lnk in u.report_model_links.all()
                if lnk.is_enabled and lnk.report_model.is_active
            ]
        )
        unit_rows.append(
            {
                "id": str(u.id),
                "code": u.code,
                "name": u.name,
                "description": u.description,
                "lookup_code": bun.lookup_code if bun else "",
                "group_code": u.group.code,
                "group_name": u.group.name,
                "group_type": u.group.group_type,
                "group_type_display": u.group.get_group_type_display(),
                "status": u.connection_status,
                "status_display": u.get_connection_status_display(),
                "setup_status": u.setup_status,
                "setup_status_display": u.get_setup_status_display(),
                "sync_required": u.sync_required,
                "archive_designation": u.get_archive_designation_display(),
                "active_operators": bu_counts.get(u.id, 0),
                "ssc_active": u.ssc_active,
                "ssc_connectivity": u.get_ssc_connectivity_status_display(),
                "data_access_group": u.data_access_group.code if u.data_access_group_id else "Unrestricted",
                "language_code": u.language_code,
                "language_description": u.language_description,
                "pivot_currency": f"Value {cfg.pivot_currency}" if cfg else "Value 1",
                "v1_currency_code": cfg.v1_currency_code if cfg and cfg.v1_currency_code else "Unset",
                "v1_balancing": cfg.get_v1_balancing_mode_display() if cfg else "Manual",
                "v2_post_rule": cfg.get_v2_post_rule_display() if cfg else "Undefined",
                "v3_summary": (
                    f"{cfg.get_v3_value_type_display()} ({cfg.v3_currency_code or '—'})"
                    if cfg and cfg.v3_value_type != "NOT_DEFINED"
                    else "Not Defined"
                ),
                "v4_enabled": bool(cfg and cfg.v4_enabled),
                "v5_enabled": bool(cfg and cfg.v5_enabled),
                "memo_enabled": bool(cfg and cfg.memo_enabled),
                "effective_max_periods": cfg.effective_max_periods if cfg else 12,
                "primary_budget_ledger": cfg.primary_budget_ledger if cfg and cfg.primary_budget_ledger else "None",
                "purchase_commitment_ledger": cfg.purchase_commitment_ledger if cfg and cfg.purchase_commitment_ledger else "None",
                "expected_revenue_ledger": cfg.expected_revenue_ledger if cfg and cfg.expected_revenue_ledger else "None",
                "active_ledgers": ", ".join(active_ledgers) if active_ledgers else "A",
                "report_models": ", ".join(rm_codes) if rm_codes else "None",
                "payment_drive_path": (
                    (cfg.payment_drive_path or "—") if (cfg and show_sensitive_paths) else "[Restricted]"
                ),
                "last_action_code": u.last_action_code,
                "last_action_at": u.last_action_at.isoformat() if u.last_action_at else None,
            }
        )

    payload = {
        "report_title": "Business Unit Administration Report",
        "generated_at": now.isoformat(),
        "generated_by": getattr(user, "email", "") or "system",
        "scope_type": norm_scope,
        "scope_label": scope_label,
        "organization": {
            "id": str(domain.organization_id),
            "code": domain.organization.code,
            "name": domain.organization.name,
        },
        "domain": {
            "id": str(domain.id),
            "code": domain.code,
            "name": domain.name,
            "status": domain.get_connection_status_display(),
            "sync_required": domain.sync_required,
            "active_operators": dom_counts.get(domain.id, 0),
            "language": f"{domain.language_description} ({domain.language_code})",
        },
        "summary": {
            "group_count": len(group_rows),
            "business_unit_count": len(unit_rows),
            "live_units": sum(1 for r in unit_rows if r["group_type"] == GroupType.LIVE),
            "store_units": sum(1 for r in unit_rows if r["group_type"] in (GroupType.STORE, GroupType.PACKED_STORE)),
            "online_units": sum(1 for r in unit_rows if r["status"] == "ONLINE"),
            "sync_needed_units": sum(1 for r in unit_rows if r["sync_required"]),
        },
        "groups": group_rows,
        "business_units": unit_rows,
    }

    record_bua_audit(
        entity_type=AuditEntityType.DOMAIN,
        entity_id=str(domain.id),
        entity_code=domain.code,
        action_code="GENERATE_BUA_REPORT",
        action_description=(
            f"Generated BUA Report ({norm_scope}: {scope_label}) covering "
            f"{len(group_rows)} group(s) and {len(unit_rows)} authorized business unit(s)."
        ),
        operator=user,
        domain=domain,
        new_values={
            "scope_type": norm_scope,
            "scope_label": scope_label,
            "group_count": len(group_rows),
            "business_unit_count": len(unit_rows),
        },
        request=request,
        central_event=AuditEvent.BUA_REPORT_GENERATED,
    )
    return payload


# ── Pure-Python Zero-Dependency PDF 1.4 Writer ───────────────────────────────


def _pdf_escape(text: str) -> str:
    ascii_safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_bua_report_pdf(payload: dict) -> bytes:
    """Render a multi-page landscape/letter PDF 1.4 binary without external dependencies."""
    lines: list[tuple[str, bool]] = [
        (f"ENTERPRISE ERP — {payload['report_title'].upper()}", True),
        (
            f"Organization: {payload['organization']['name']} ({payload['organization']['code']}) | "
            f"Domain: {payload['domain']['name']}",
            False,
        ),
        (
            f"Scope: {payload['scope_label']} | Generated: {payload['generated_at'][:19].replace('T', ' ')} UTC | "
            f"By: {payload['generated_by']}",
            False,
        ),
        (
            f"Summary: {payload['summary']['group_count']} Group(s) | "
            f"{payload['summary']['business_unit_count']} Authorized BU(s) | "
            f"Live: {payload['summary']['live_units']} | Store: {payload['summary']['store_units']} | "
            f"Online: {payload['summary']['online_units']} | Sync Needed: {payload['summary']['sync_needed_units']}",
            True,
        ),
        ("", False),
        ("BUSINESS UNIT GROUPS", True),
        (
            f"{'CODE':<14} {'NAME':<28} {'TYPE':<14} {'STATUS':<14} {'BUs':<8} {'SYNC':<8} {'OPS':<5}",
            True,
        ),
        ("-" * 98, False),
    ]
    for g in payload["groups"]:
        lines.append(
            (
                f"{g['code'][:13]:<14} {g['name'][:27]:<28} {g['group_type_display'][:13]:<14} "
                f"{g['status_display'][:13]:<14} {str(g['authorized_unit_count']) + '/100':<8} "
                f"{'YES' if g['sync_required'] else 'NO':<8} {g['active_operators']:<5}",
                False,
            )
        )

    lines.append(("", False))
    lines.append(("AUTHORIZED BUSINESS UNITS CONFIGURATION", True))
    lines.append(
        (
            f"{'BU':<5} {'NAME':<20} {'GROUP':<11} {'TYPE':<12} {'STATUS':<10} {'SETUP':<11} "
            f"{'V1':<5} {'LEDGERS':<10} {'RMD':<12}",
            True,
        )
    )
    lines.append(("-" * 98, False))
    for u in payload["business_units"]:
        lines.append(
            (
                f"{u['code']:<5} {u['name'][:19]:<20} {u['group_code'][:10]:<11} "
                f"{u['group_type_display'][:11]:<12} {u['status_display'][:9]:<10} "
                f"{u['setup_status_display'][:10]:<11} {u['v1_currency_code'][:4]:<5} "
                f"{u['active_ledgers'][:9]:<10} {u['report_models'][:11]:<12}",
                False,
            )
        )

    # Paginate (~50 lines per portrait letter page)
    page_size = 50
    pages_lines = [lines[i : i + page_size] for i in range(0, len(lines), page_size)] or [[("Empty Report", False)]]

    # Build PDF objects manually
    # 1: Catalog, 2: Pages, 3: Font Courier, 4: Font Courier-Bold
    objects: list[bytes] = []
    page_obj_nums: list[int] = []

    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(b"PLACEHOLDER_PAGES")
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n")
    objects.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold >>\nendobj\n")

    next_num = 5
    for idx, page_lines in enumerate(pages_lines, start=1):
        stream_cmds = ["BT", "36 756 Td", "12 TL"]
        for line_text, is_bold in page_lines:
            font_ref = "/F2 8 Tf" if is_bold else "/F1 8 Tf"
            stream_cmds.append(font_ref)
            stream_cmds.append(f"({_pdf_escape(line_text)}) Tj T*")
        stream_cmds.append(f"/F1 7.5 Tf 36 28 Td (Page {idx} of {len(pages_lines)}) Tj")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

        content_num = next_num
        page_num = next_num + 1
        next_num += 2
        page_obj_nums.append(page_num)

        objects.append(
            f"{content_num} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )
        objects.append(
            (
                f"{page_num} 0 obj\n"
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {content_num} 0 R >>\nendobj\n"
            ).encode("ascii")
        )

    kids = " ".join(f"{n} 0 R" for n in page_obj_nums)
    objects[1] = f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>\nendobj\n".encode("ascii")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


# ── Pure-Python Zero-Dependency OOXML (.xlsx) Writer ─────────────────────────


def _col_letter(col_idx_1based: int) -> str:
    s = ""
    n = col_idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def _build_sheet_xml(rows: list[list[object]]) -> bytes:
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        "<sheetData>",
    ]
    for r_idx, row in enumerate(rows, start=1):
        parts.append(f'<row r="{r_idx}">')
        for c_idx, val in enumerate(row, start=1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, bool):
                parts.append(f'<c r="{ref}" t="inlineStr"><is><t>{"Yes" if val else "No"}</t></is></c>')
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                parts.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                text = "" if val is None else str(val)
                parts.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(text)}</t></is></c>')
        parts.append("</row>")
    parts.append("</sheetData></worksheet>")
    return "".join(parts).encode("utf-8")


def render_bua_report_xlsx(payload: dict) -> bytes:
    """Generate a valid multi-sheet Excel (.xlsx) workbook using OOXML standard."""
    summary_rows = [
        ["Report Title", payload["report_title"]],
        ["Organization", f"{payload['organization']['name']} ({payload['organization']['code']})"],
        ["Domain", f"{payload['domain']['name']} ({payload['domain']['code']})"],
        ["Scope", payload["scope_label"]],
        ["Generated At (UTC)", payload["generated_at"]],
        ["Generated By", payload["generated_by"]],
        ["Groups Included", payload["summary"]["group_count"]],
        ["Business Units Included", payload["summary"]["business_unit_count"]],
        ["Live Units", payload["summary"]["live_units"]],
        ["Store / Packed Store Units", payload["summary"]["store_units"]],
        ["Online Units", payload["summary"]["online_units"]],
        ["Synchronization Needed Units", payload["summary"]["sync_needed_units"]],
    ]

    group_rows: list[list[object]] = [
        ["Group Code", "Group Name", "Group Type", "Status", "Authorized Units", "Total Units / 100", "Sync Needed", "Active Operators", "SSC Active", "Language", "Last Action Code"],
    ]
    for g in payload["groups"]:
        group_rows.append(
            [
                g["code"],
                g["name"],
                g["group_type_display"],
                g["status_display"],
                g["authorized_unit_count"],
                f"{g['total_unit_count']} / {g['max_business_units']}",
                g["sync_required"],
                g["active_operators"],
                g["ssc_active"],
                g["language_description"],
                g["last_action_code"],
            ]
        )

    bu_rows: list[list[object]] = [
        [
            "BU Code",
            "Business Unit Name",
            "Lookup Code",
            "Group Code",
            "Group Name",
            "Group Type",
            "Status",
            "Setup Status",
            "Sync Needed",
            "Archive Designation",
            "Active Operators",
            "Pivot Value",
            "V1 Base CCY",
            "V1 Balancing",
            "V2 Rule",
            "V3 Value Type / CCY",
            "V4 Enabled",
            "V5 Enabled",
            "Memo Enabled",
            "Max Periods",
            "Primary Budget Ledger",
            "Purchase Commitment Ledger",
            "Expected Revenue Ledger",
            "Active Ledgers",
            "Report Models",
            "Data Access Group",
            "SSC Active",
            "Payment Drive",
            "Language",
            "Last Action",
        ]
    ]
    for u in payload["business_units"]:
        bu_rows.append(
            [
                u["code"],
                u["name"],
                u["lookup_code"],
                u["group_code"],
                u["group_name"],
                u["group_type_display"],
                u["status_display"],
                u["setup_status_display"],
                u["sync_required"],
                u["archive_designation"],
                u["active_operators"],
                u["pivot_currency"],
                u["v1_currency_code"],
                u["v1_balancing"],
                u["v2_post_rule"],
                u["v3_summary"],
                u["v4_enabled"],
                u["v5_enabled"],
                u["memo_enabled"],
                u["effective_max_periods"],
                u["primary_budget_ledger"],
                u["purchase_commitment_ledger"],
                u["expected_revenue_ledger"],
                u["active_ledgers"],
                u["report_models"],
                u["data_access_group"],
                u["ssc_active"],
                u["payment_drive_path"],
                f"{u['language_description']} ({u['language_code']})",
                u["last_action_code"],
            ]
        )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet3.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            "<sheets>"
            '<sheet name="Summary" sheetId="1" r:id="rId1"/>'
            '<sheet name="Business Unit Groups" sheetId="2" r:id="rId2"/>'
            '<sheet name="Business Units" sheetId="3" r:id="rId3"/>'
            "</sheets></workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet3.xml"/>'
            '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
            "</styleSheet>",
        )
        zf.writestr("xl/worksheets/sheet1.xml", _build_sheet_xml(summary_rows))
        zf.writestr("xl/worksheets/sheet2.xml", _build_sheet_xml(group_rows))
        zf.writestr("xl/worksheets/sheet3.xml", _build_sheet_xml(bu_rows))

    return buf.getvalue()
