"""Automated tests for Phase 8 — BUA Administration Reporting & Global Function Search."""
import io
import zipfile

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role, User
from audit.models import AuditEvent, AuditLog
from bua.models import (
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitConfig,
    BusinessUnitGroup,
    BusinessUnitUserAccess,
    ConnectionStatus,
    CurrencyCode,
    GroupType,
)
from bua.services import get_or_create_domain_for_organization
from licensing.models import ClientOrganization


class BUAPhase8ReportAndSearchTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.org_a = ClientOrganization.objects.create(
            name="Acme Corp", code="acme", contact_email="ops@acme.test"
        )
        self.org_b = ClientOrganization.objects.create(
            name="Beta Ltd", code="beta", contact_email="ops@beta.test"
        )
        self.domain_a = get_or_create_domain_for_organization(self.org_a)
        self.domain_b = get_or_create_domain_for_organization(self.org_b)

        self.admin_a = User.objects.create_user(
            email="admin@acme.test",
            password="secret-pass-123",
            first_name="Ada",
            last_name="Admin",
            role=Role.ADMIN,
            organization=self.org_a,
        )
        self.finance_a = User.objects.create_user(
            email="fin@acme.test",
            password="secret-pass-123",
            first_name="Fin",
            last_name="User",
            role=Role.FINANCIAL_USER,
            organization=self.org_a,
        )
        self.auditor_a = User.objects.create_user(
            email="audit@acme.test",
            password="secret-pass-123",
            first_name="Aud",
            last_name="Itor",
            role=Role.AUDITOR,
            organization=self.org_a,
        )

        self.live_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="LIVE-GRP",
            name="Live Operations",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.store_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="STORE-GRP",
            name="Archive Store",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )
        self.bu_fin = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="FIN",
            name="Finance Core",
            description="Finance Core",
            connection_status=ConnectionStatus.ONLINE,
        )
        self.bu_hr = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="HRM",
            name="Human Resources",
            description="Human Resources",
            connection_status=ConnectionStatus.ONLINE,
        )
        self.bu_store = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.store_grp,
            code="FIN",
            name="Finance Store Copy",
            description="Finance Store Copy",
            connection_status=ConnectionStatus.OFFLINE,
        )

        CurrencyCode.objects.create(
            domain=self.domain_a,
            code="USD",
            name="US Dollar",
            decimal_places=2,
            is_active=True,
        )

        for bu, drive in (
            (self.bu_fin, r"\\fs-prod\payments\fin"),
            (self.bu_hr, r"\\fs-prod\payments\hrm"),
        ):
            cfg, _ = BusinessUnitConfig.objects.get_or_create(business_unit=bu)
            cfg.v1_currency_code = "USD"
            cfg.payment_drive_path = drive
            cfg.save()

        # Explicitly authorize finance_a on FIN only, and auditor_a on FIN + bu_store
        BusinessUnitUserAccess.objects.create(business_unit=self.bu_fin, user=self.finance_a)
        BusinessUnitUserAccess.objects.create(business_unit=self.bu_fin, user=self.auditor_a)
        BusinessUnitUserAccess.objects.create(business_unit=self.bu_store, user=self.auditor_a)

    def test_admin_report_preview_full_scope_and_audit(self):
        self.client.force_authenticate(user=self.admin_a)
        resp = self.client.get("/api/v1/bua/report/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        self.assertEqual(data["summary"]["group_count"], 2)
        self.assertEqual(data["summary"]["business_unit_count"], 3)
        fin_row = next(
            r for r in data["business_units"] if r["code"] == "FIN" and r["group_type"] == GroupType.LIVE
        )
        self.assertEqual(fin_row["payment_drive_path"], r"\\fs-prod\payments\fin")
        self.assertEqual(fin_row["active_ledgers"], "A")

        self.assertTrue(
            BUAAuditLog.objects.filter(
                domain=self.domain_a, action_code="GENERATE_BUA_REPORT"
            ).exists()
        )
        self.assertTrue(
            AuditLog.objects.filter(
                actor=self.admin_a,
                object_id=str(self.domain_a.id),
                event=AuditEvent.BUA_REPORT_GENERATED,
            ).exists()
        )

    def test_report_enforces_user_scoping_and_masks_sensitive_paths(self):
        # financial_user sees only granted LIVE business units & payment_drive_path is masked
        self.client.force_authenticate(user=self.finance_a)
        resp = self.client.get("/api/v1/bua/report/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["business_units"]), 1)
        self.assertEqual(data["business_units"][0]["id"], str(self.bu_fin.id))
        self.assertEqual(data["business_units"][0]["payment_drive_path"], "[Restricted]")

        # Direct request for unauthorized BU returns 403
        denied = self.client.get(
            "/api/v1/bua/report/",
            {"scope_type": "BUSINESS_UNIT", "business_unit_id": str(self.bu_hr.id)},
        )
        self.assertEqual(denied.status_code, 403)

        # auditor sees granted LIVE + STORE units, also masked payment_drive_path
        self.client.force_authenticate(user=self.auditor_a)
        aud_resp = self.client.get("/api/v1/bua/report/")
        self.assertEqual(aud_resp.status_code, 200)
        aud_ids = {r["id"] for r in aud_resp.json()["business_units"]}
        self.assertEqual(aud_ids, {str(self.bu_fin.id), str(self.bu_store.id)})
        for row in aud_resp.json()["business_units"]:
            self.assertEqual(row["payment_drive_path"], "[Restricted]")

    def test_report_cross_org_denied_and_invalid_export_rejected(self):
        self.client.force_authenticate(user=self.admin_a)
        cross = self.client.get("/api/v1/bua/report/", {"organization_id": str(self.org_b.id)})
        self.assertEqual(cross.status_code, 403)

        bad_fmt = self.client.get("/api/v1/bua/report/", {"export": "xml"})
        self.assertEqual(bad_fmt.status_code, 400)

    def test_report_pdf_and_xlsx_exports_are_valid_and_scoped(self):
        self.client.force_authenticate(user=self.finance_a)

        pdf_resp = self.client.get("/api/v1/bua/report/", {"export": "pdf"})
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp["Content-Type"], "application/pdf")
        self.assertTrue(pdf_resp.content.startswith(b"%PDF-1.4"))
        self.assertTrue(pdf_resp.content.rstrip().endswith(b"%%EOF"))

        xlsx_resp = self.client.get("/api/v1/bua/report/", {"export": "xlsx"})
        self.assertEqual(xlsx_resp.status_code, 200)
        self.assertEqual(
            xlsx_resp["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        with zipfile.ZipFile(io.BytesIO(xlsx_resp.content), "r") as zf:
            names = set(zf.namelist())
            self.assertTrue(
                {
                    "[Content_Types].xml",
                    "xl/workbook.xml",
                    "xl/worksheets/sheet1.xml",
                    "xl/worksheets/sheet2.xml",
                    "xl/worksheets/sheet3.xml",
                }.issubset(names)
            )
            sheet3_xml = zf.read("xl/worksheets/sheet3.xml").decode("utf-8")
            self.assertIn("FIN", sheet3_xml)
            self.assertIn("[Restricted]", sheet3_xml)
            self.assertNotIn("HRM", sheet3_xml)
            self.assertNotIn(r"\\fs-prod\payments\fin", sheet3_xml)

    def test_global_function_search_registry_respects_permissions_and_aliases(self):
        # Admin sees BUA History (BUH) and can resolve aliases/codes to single canonical entries
        self.client.force_authenticate(user=self.admin_a)
        admin_all = self.client.get("/api/v1/erp/functions/")
        self.assertEqual(admin_all.status_code, 200)
        admin_codes = [fn["lookup_code"] for fn in admin_all.json()["results"]]
        self.assertIn("BUH", admin_codes)
        self.assertEqual(len(admin_codes), len(set(admin_codes)))

        len_alias = self.client.get("/api/v1/erp/functions/", {"lookup": "LEN"})
        self.assertEqual(len_alias.status_code, 200)
        self.assertEqual(len_alias.json()["lookup_code"], "JNT")
        self.assertEqual(len_alias.json()["canonical_route"], "/gl/journals")

        les_lookup = self.client.get("/api/v1/erp/functions/", {"lookup": "LES"})
        self.assertEqual(les_lookup.status_code, 200)
        self.assertEqual(les_lookup.json()["canonical_route"], "/gl/setup/ledger-setup")

        # Partial query "les" must return LES first and NOT falsely match prose description words like "Lifecycles"
        les_query = self.client.get("/api/v1/erp/functions/", {"q": "les"})
        self.assertEqual(les_query.status_code, 200)
        les_codes = [fn["lookup_code"] for fn in les_query.json()["results"]]
        self.assertEqual(les_codes[0], "LES")
        self.assertNotIn("BUA", les_codes)

        # Query "ledger" ranks prefix/exact matches before secondary word matches
        ledger_query = self.client.get("/api/v1/erp/functions/", {"q": "ledger"})
        self.assertEqual(ledger_query.status_code, 200)
        ledger_codes = [fn["lookup_code"] for fn in ledger_query.json()["results"]]
        self.assertTrue(all(c in ledger_codes[:4] for c in ("LGA", "LGB", "LES")))

        # Financial user does NOT have can_view_bua_history -> BUH must be excluded
        self.client.force_authenticate(user=self.finance_a)
        fin_search = self.client.get("/api/v1/erp/functions/", {"q": "History"})
        self.assertEqual(fin_search.status_code, 200)
        self.assertEqual([fn["lookup_code"] for fn in fin_search.json()["results"]], [])

        fin_buh = self.client.get("/api/v1/erp/functions/", {"lookup": "BUH"})
        self.assertEqual(fin_buh.status_code, 404)
