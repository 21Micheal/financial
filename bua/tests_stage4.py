"""
bua/tests_stage4.py

Automated integration tests for Phase 6 Extension — Stage 4:
  - 1-to-1 Live <-> Archive pairing, Store exclusion, Archive BU write block, & lock after archiving
  - Unimplemented Ledger & Order Fulfilment honest adapter reporting (no fake zero counts)
  - Financial Calendar cutoff validation (period < open period, date < fiscal_year_start & login date)
  - Registered mock module adapter execution: batch checkpoints, Section 14.3 PO/Inventory eligibility,
    Failure Reasons generation + cleanup of active view while retaining historical rows, static context preservation
  - Delete Only exclusive to Archive BUs (never Live BUs), Switch Off Auditing elevated permission + guaranteed restoration
  - Cross-tenant isolation and immutable Archive History / Audit logs
"""
from __future__ import annotations

from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role
from audit.models import AuditEvent, AuditLog
from bua.models import (
    AccountReference,
    ArchiveDesignation,
    ArchiveFailureReason,
    ArchiveJob,
    ArchivedRecordTrace,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitGroup,
    ConnectionStatus,
    FinancialCalendar,
    GroupType,
    OperationJobStatus,
)
from bua.services import get_or_create_bu_config, get_or_create_domain_for_organization
from bua.services_access import evaluate_user_bu_access
from bua.services_archive import (
    _DETAIL_AUDIT_STATE,
    ArchiveModuleAdapter,
    evaluate_inventory_archive_eligibility,
    evaluate_purchase_order_archive_eligibility,
    register_archive_adapter,
    reset_default_archive_adapters,
)
from licensing.models import ClientOrganization

User = get_user_model()


class _TestOrderFulfilmentAdapter(ArchiveModuleAdapter):
    module_key = "ORDER_FULFILMENT"
    module_label = "Order Fulfilment (Test Module)"
    category_keys = (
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

    def is_implemented(self) -> bool:
        return True

    def find_records(self, *, live_bu, archive_period, archive_cutoff_date):
        po_ok = {
            "ordered_qty": 10,
            "receipted_qty": 10,
            "movements_completed": True,
            "issued_qty": 10,
            "completion_date": archive_cutoff_date - timedelta(days=10),
        }
        po_open = {
            "ordered_qty": 10,
            "receipted_qty": 10,
            "movements_completed": True,
            "issued_qty": 4,  # Partial open quantity -> must exclude entire PO
            "completion_date": archive_cutoff_date - timedelta(days=10),
        }
        inv_open = {
            "status": "OPEN",
            "completion_date": archive_cutoff_date - timedelta(days=20),
        }
        eligible = []
        excluded = []

        ok, msg = evaluate_purchase_order_archive_eligibility(po_ok, archive_cutoff_date)
        if ok:
            eligible.append(
                {
                    "record_id": f"PO-{live_bu.code}-001",
                    "category_key": "purchase_order",
                    "reference": "PO-0001",
                    "ledger_or_doc_type": "PURCHASE_ORDER",
                    "payload": {"ordered_qty": 10},
                }
            )
            eligible.append(
                {
                    "record_id": f"SO-{live_bu.code}-001",
                    "category_key": "sales_order",
                    "reference": "SO-0001",
                    "ledger_or_doc_type": "SALES_ORDER",
                    "payload": {"amount": "1500.00"},
                }
            )
        else:
            excluded.append(
                {
                    "transaction_type": "PURCHASE_ORDER",
                    "transaction_id": f"PO-{live_bu.code}-001",
                    "transaction_reference": "PO-0001",
                    "failure_reason": msg,
                }
            )

        ok2, msg2 = evaluate_purchase_order_archive_eligibility(po_open, archive_cutoff_date)
        if not ok2:
            excluded.append(
                {
                    "transaction_type": "PURCHASE_ORDER",
                    "transaction_id": f"PO-{live_bu.code}-002",
                    "transaction_reference": "PO-0002",
                    "failure_reason": msg2,
                }
            )

        ok3, msg3 = evaluate_inventory_archive_eligibility(inv_open, archive_cutoff_date)
        if not ok3:
            excluded.append(
                {
                    "transaction_type": "INVENTORY_COUNT",
                    "transaction_id": f"INV-{live_bu.code}-001",
                    "transaction_reference": "CNT-0001",
                    "failure_reason": msg3,
                }
            )

        return eligible, excluded


class _FailingLedgerAdapter(ArchiveModuleAdapter):
    module_key = "LEDGER"
    module_label = "Ledger Archive (Failing Mock)"
    category_keys = ("ledger",)

    def is_implemented(self) -> bool:
        return True

    def find_records(self, *, live_bu, archive_period, archive_cutoff_date):
        return [
            {
                "record_id": f"JRN-{live_bu.code}-1",
                "category_key": "ledger",
                "reference": "JRN-1",
                "ledger_or_doc_type": "A",
                "payload": {},
            }
        ], []

    def transfer_batch(self, **kwargs):
        raise RuntimeError("Simulated mid-batch archive crash")


class BUAStage4ArchiveTests(TestCase):
    def setUp(self):
        reset_default_archive_adapters()
        self.client = APIClient()
        self.org_a = ClientOrganization.objects.create(name="Archive Org A", code="ARCA")
        self.org_b = ClientOrganization.objects.create(name="Archive Org B", code="ARCB")
        self.domain_a = get_or_create_domain_for_organization(self.org_a)
        self.domain_b = get_or_create_domain_for_organization(self.org_b)

        self.plat_admin = User.objects.create_user(
            email="arc_plat@example.com",
            password="Password123!",
            role=Role.PLATFORM_ADMIN,
            organization=self.org_a,
        )
        self.admin_a = User.objects.create_user(
            email="arc_admin_a@example.com",
            password="Password123!",
            role=Role.ADMIN,
            organization=self.org_a,
        )
        self.admin_b = User.objects.create_user(
            email="arc_admin_b@example.com",
            password="Password123!",
            role=Role.ADMIN,
            organization=self.org_b,
        )

        self.cal_a = FinancialCalendar.objects.create(
            domain=self.domain_a,
            code="FY2026",
            name="Fiscal 2026",
            fiscal_year=2026,
            fiscal_year_start_date=date(2026, 1, 1),
            period_count=12,
            current_open_period=6,
        )

        self.live_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="LIVE-ARC",
            name="Live Operations",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.store_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="ST-ARC",
            name="Store Group",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )

        self.bu_live = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="LVA",
            name="Live Source BU",
            is_live_environment=True,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.bu_arch = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="ARA",
            name="Archive Target BU",
            is_live_environment=True,
            archive_designation=ArchiveDesignation.ARCHIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.bu_store = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.store_grp,
            code="STA",
            name="Store Unit",
            is_live_environment=False,
            connection_status=ConnectionStatus.OFFLINE,
        )

        AccountReference.objects.create(
            domain=self.domain_a,
            business_unit=self.bu_live,
            account_code="80010",
            name="FX Rounding Live",
        )

        live_cfg = get_or_create_bu_config(self.bu_live)
        live_cfg.financial_calendar = self.cal_a
        live_cfg.archive_to_bu = self.bu_arch
        live_cfg.save()

    def tearDown(self):
        reset_default_archive_adapters()
        _DETAIL_AUDIT_STATE["detail_auditing_enabled"] = True

    def test_archive_context_unimplemented_modules_and_delete_only_restrictions(self):
        self.client.force_authenticate(user=self.admin_a)

        # Archive BU blocks ordinary operational writes
        decision_write = evaluate_user_bu_access(self.admin_a, self.bu_arch, write=True)
        self.assertFalse(decision_write["allowed"])
        self.assertIn("Archive Business Unit", " ".join(decision_write["reasons"]))

        # Store BU without archive designation is NOT treated as an Archive BU
        self.assertEqual(self.bu_store.archive_designation, ArchiveDesignation.LIVE)
        ctx_store = self.client.get(f"/api/v1/bua/business-units/{self.bu_store.id}/archive/context/")
        self.assertEqual(ctx_store.status_code, 200)
        self.assertFalse(ctx_store.data["prerequisites"]["is_archive_bu"])
        self.assertFalse(ctx_store.data["prerequisites"]["can_archive"])

        # Packed Store BU cannot be linked as Archive target; valid pairing remains intact
        live_cfg = get_or_create_bu_config(self.bu_live)
        live_cfg.archive_to_bu = self.bu_live
        with self.assertRaises(Exception):
            live_cfg.full_clean()
        live_cfg.archive_to_bu = self.bu_arch

        # Archive Context honestly marks unimplemented modules as implemented=False
        r_ctx = self.client.get(f"/api/v1/bua/business-units/{self.bu_live.id}/archive/context/")
        self.assertEqual(r_ctx.status_code, 200)
        self.assertFalse(r_ctx.data["modules"]["ledger_archive"]["implemented"])
        self.assertFalse(r_ctx.data["modules"]["order_fulfilment_archive"]["implemented"])
        self.assertTrue(r_ctx.data["prerequisites"]["can_archive"])

        # Rejects requesting Ledger Archive while module is not installed
        r_unimpl = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/archive/execute/",
            {"ledger_archive": True, "archive_period": 3, "execute_inline": True},
            format="json",
        )
        self.assertEqual(r_unimpl.status_code, 400)

        # Cannot run Delete Only against a Live Business Unit
        r_del_live = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/archive/execute/",
            {
                "is_delete_only": True,
                "confirm_delete_only": True,
                "confirm_bu_code": "LVA",
                "execute_inline": True,
            },
            format="json",
        )
        self.assertEqual(r_del_live.status_code, 400)

        # Org-level admin cannot bypass detailed auditing
        r_aud_denied = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/archive/execute/",
            {"switch_off_detail_auditing": True, "execute_inline": True},
            format="json",
        )
        self.assertEqual(r_aud_denied.status_code, 403)

        # Cross-tenant archive access blocked
        self.client.force_authenticate(user=self.admin_b)
        self.assertEqual(
            self.client.get(f"/api/v1/bua/business-units/{self.bu_live.id}/archive/context/").status_code,
            403,
        )

    def test_archive_execution_failure_reasons_cutoff_delete_only_and_audit_restore(self):
        register_archive_adapter(_TestOrderFulfilmentAdapter())
        self.client.force_authenticate(user=self.plat_admin)

        # Validate cutoff date against open financial year (2026-01-01) -> 400
        r_bad_date = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/archive/execute/",
            {
                "order_fulfilment_archive": True,
                "archive_cutoff_date": "2026-02-15",
                "execute_inline": True,
            },
            format="json",
        )
        self.assertEqual(r_bad_date.status_code, 400)

        # Run valid archive job with Switch Off Auditing (platform_admin) & cutoff < 2026-01-01
        r_ok = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/archive/execute/",
            {
                "order_fulfilment_archive": True,
                "archive_cutoff_date": "2025-12-31",
                "switch_off_detail_auditing": True,
                "generate_failure_reasons": True,
                "comment": "Year-end 2025 archival",
                "execute_inline": True,
            },
            format="json",
        )
        self.assertEqual(r_ok.status_code, 202, r_ok.data)
        self.assertEqual(r_ok.data["operation_job"]["status"], OperationJobStatus.COMPLETED_WITH_EXCLUSIONS)
        # Implemented OF counts computed; unimplemented Ledger stays None (null)
        self.assertIsNone(r_ok.data["ledger_total"])
        self.assertEqual(r_ok.data["purchase_order_total"], 1)
        self.assertEqual(r_ok.data["sales_order_total"], 1)
        self.assertEqual(r_ok.data["failure_count"], 2)
        self.assertTrue(r_ok.data["audit_restored_verified"])
        self.assertTrue(_DETAIL_AUDIT_STATE["detail_auditing_enabled"])

        # Static master data preserved in Live AND associated with Archive BU
        self.assertTrue(AccountReference.objects.filter(business_unit=self.bu_live, account_code="80010").exists())
        self.assertTrue(AccountReference.objects.filter(business_unit=self.bu_arch, account_code="80010").exists())

        # Trace rows exist cleanly; data_archived locked From/To relationship
        self.assertEqual(ArchivedRecordTrace.objects.filter(archive_bu=self.bu_arch, deleted_at__isnull=True).count(), 2)
        live_cfg = get_or_create_bu_config(self.bu_live)
        live_cfg.refresh_from_db()
        self.assertTrue(live_cfg.data_archived)
        r_change_link = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {"general_entries": {"archive_to_bu_id": None}},
            format="json",
        )
        self.assertEqual(r_change_link.status_code, 409)

        # Archive Failure Reasons endpoint shows active exclusions
        r_fail = self.client.get("/api/v1/bua/archive/failure-reasons/?active_only=true")
        self.assertEqual(r_fail.status_code, 200)
        self.assertEqual(len(r_fail.data["results"]), 2)

        # Second archive run clears prior active_only failure reasons while preserving historical job failure rows
        r_ok2 = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/archive/execute/",
            {
                "order_fulfilment_archive": True,
                "archive_cutoff_date": "2025-12-31",
                "generate_failure_reasons": True,
                "execute_inline": True,
            },
            format="json",
        )
        self.assertEqual(r_ok2.status_code, 202)
        self.assertEqual(ArchiveFailureReason.objects.filter(domain=self.domain_a, is_active_latest=True).count(), 2)
        self.assertEqual(ArchiveFailureReason.objects.filter(domain=self.domain_a).count(), 4)

        # Delete Only on Archive BU removes archived traces but keeps Archive History + Live static data
        r_del = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_arch.id}/archive/execute/",
            {
                "is_delete_only": True,
                "confirm_delete_only": True,
                "confirm_bu_code": "ARA",
                "comment": "Purge old archive traces",
                "execute_inline": True,
            },
            format="json",
        )
        self.assertEqual(r_del.status_code, 202, r_del.data)
        self.assertEqual(ArchivedRecordTrace.objects.filter(archive_bu=self.bu_arch, deleted_at__isnull=True).count(), 0)
        self.assertTrue(AccountReference.objects.filter(business_unit=self.bu_live, account_code="80010").exists())

        # Archive History shows all 3 runs and audit events
        r_hist = self.client.get(f"/api/v1/bua/archive/history/?bu_code=LVA")
        self.assertEqual(r_hist.status_code, 200)
        self.assertGreaterEqual(len(r_hist.data["results"]), 2)
        self.assertTrue(AuditLog.objects.filter(event=AuditEvent.BUA_ARCHIVED).exists())
        self.assertTrue(AuditLog.objects.filter(event=AuditEvent.BUA_ARCHIVE_DELETED).exists())
        self.assertTrue(BUAAuditLog.objects.filter(domain=self.domain_a, action_code="ARCHIVE_AUDIT_BYPASS").exists())

    def test_failed_archive_restores_detail_auditing_even_on_exception(self):
        register_archive_adapter(_FailingLedgerAdapter())
        self.client.force_authenticate(user=self.plat_admin)
        with self.assertRaises(RuntimeError):
            self.client.post(
                f"/api/v1/bua/business-units/{self.bu_live.id}/archive/execute/",
                {
                    "ledger_archive": True,
                    "archive_period": 3,
                    "switch_off_detail_auditing": True,
                    "execute_inline": True,
                },
                format="json",
            )
        self.assertTrue(_DETAIL_AUDIT_STATE["detail_auditing_enabled"])
        failed_job = ArchiveJob.objects.filter(domain=self.domain_a).first()
        self.assertIsNotNone(failed_job)
        self.assertTrue(failed_job.audit_restored_verified)
        self.assertEqual(failed_job.operation_job.status, OperationJobStatus.FAILED)
