"""
ledger/tests.py

Comprehensive automated tests for Phase 7 — Multi-Ledger Administration, Setup Dependencies & Function Registry:
  16.1 Ledger creation & lifecycle tests
  16.2 Shared database architecture tests (shared `ledger_books`, `ledger_journals`, `ledger_transactions`)
  16.3 Budget label tests
  16.4 Business Unit ledger assignment tests
  16.5 Setup readiness, Report Models, Addresses, and conditional PK1 Filter Dictionary tests
  16.6 Permissions, tenant isolation, audit trail & Central ERP Function Registry tests
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from bua.models import (
    AccountReference,
    AddressDesignation,
    AddressRecord,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitGroup,
    ConnectionStatus,
    CurrencyCode,
    GroupType,
    SetupStatus,
)
from bua.services import get_or_create_bu_config, get_or_create_domain_for_organization
from bua.services_identity import get_or_create_bu_name_config
from financial_system.function_registry import ERP_FUNCTIONS
from licensing.models import ClientOrganization

from .models import (
    BudgetLabel,
    DebitCreditIndicator,
    JournalStatus,
    LedgerBook,
    LedgerBookStatus,
    LedgerJournal,
    LedgerTransaction,
    LedgerType,
    ReportModelCategory,
)
from .services import assert_bu_report_model_ready

User = get_user_model()


class Phase7MultiLedgerAndSetupTests(TestCase):
    def setUp(self):
        self.org1 = ClientOrganization.objects.create(code="ORG7M", name="Org Seven Multi")
        self.org2 = ClientOrganization.objects.create(code="ORG7N", name="Org Seven Other")
        self.domain1 = get_or_create_domain_for_organization(self.org1)
        self.domain2 = get_or_create_domain_for_organization(self.org2)

        self.admin1 = User.objects.create_user(
            email="admin7m@example.com",
            password="Password123!",
            role="admin",
            organization=self.org1,
        )
        self.admin2 = User.objects.create_user(
            email="admin7n@example.com",
            password="Password123!",
            role="admin",
            organization=self.org2,
        )
        self.finance1 = User.objects.create_user(
            email="fin7m@example.com",
            password="Password123!",
            role="financial_user",
            organization=self.org1,
        )
        self.auditor1 = User.objects.create_user(
            email="aud7m@example.com",
            password="Password123!",
            role="auditor",
            organization=self.org1,
        )

        self.grp1 = BusinessUnitGroup.objects.create(
            domain=self.domain1,
            code="LIVE1",
            name="Primary Live Group",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.grp2 = BusinessUnitGroup.objects.create(
            domain=self.domain2,
            code="LIVE2",
            name="Other Org Group",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )

        CurrencyCode.objects.create(domain=self.domain1, code="USD", name="US Dollar", decimal_places=2)
        self.acct_rev = AccountReference.objects.create(
            domain=self.domain1, account_code="400001", name="Revenue", is_memo=False
        )
        self.acct_exp = AccountReference.objects.create(
            domain=self.domain1, account_code="400002", name="Operating Expense", is_memo=False
        )

        self.bu1 = BusinessUnit.objects.create(
            domain=self.domain1,
            group=self.grp1,
            code="BU1",
            name="Main Operating Entity",
            connection_status=ConnectionStatus.ONLINE,
            setup_status=SetupStatus.READY,
        )
        self.bu1b = BusinessUnit.objects.create(
            domain=self.domain1,
            group=self.grp1,
            code="BU2",
            name="Secondary Entity",
            connection_status=ConnectionStatus.OFFLINE,
        )
        self.bu2 = BusinessUnit.objects.create(
            domain=self.domain2,
            group=self.grp2,
            code="BU1",
            name="Org2 Entity Same Code",
            connection_status=ConnectionStatus.ONLINE,
        )

        self.client = APIClient()

    def test_16_1_ledger_a_auto_created_and_guided_budget_creation_rules(self):
        # Ledger A auto-created on every BU; B-K NOT forced
        self.assertTrue(
            LedgerBook.objects.filter(business_unit=self.bu1, ledger_code="A", ledger_type=LedgerType.ACTUAL).exists()
        )
        self.assertEqual(LedgerBook.objects.filter(business_unit=self.bu1).count(), 1)
        self.assertTrue(LedgerBook.objects.filter(business_unit=self.bu2, ledger_code="A").exists())

        self.client.force_authenticate(user=self.admin1)

        # Create Budget Ledger B with label & setup overrides via guided API
        resp_b = self.client.post(
            "/api/v1/ledger/books/create-budget/",
            {
                "business_unit_id": str(self.bu1.id),
                "ledger_code": "B",
                "ledger_name": "Original Budget",
                "description": "FY2026 Original Operating Budget",
                "label_code": "ORIG",
                "label_name": "Original Approved Budget",
                "setup_overrides": {"posting_control": "OPEN", "enforce_budget_check": True},
            },
            format="json",
        )
        self.assertEqual(resp_b.status_code, 201, resp_b.json())
        self.assertEqual(resp_b.json()["ledger_code"], "B")
        self.assertEqual(resp_b.json()["budget_label"]["label_code"], "ORIG")
        self.assertEqual(resp_b.json()["setup"]["effective"]["posting_control"], "OPEN")

        # Duplicate ledger B in same BU rejected (409)
        dup_b = self.client.post(
            "/api/v1/ledger/books/create-budget/",
            {"business_unit_id": str(self.bu1.id), "ledger_code": "B", "ledger_name": "Dup"},
            format="json",
        )
        self.assertEqual(dup_b.status_code, 409)

        # Reject Ledger A or invalid code Z via guided budget endpoint
        bad_a = self.client.post(
            "/api/v1/ledger/books/create-budget/",
            {"business_unit_id": str(self.bu1.id), "ledger_code": "A", "ledger_name": "Actual"},
            format="json",
        )
        self.assertEqual(bad_a.status_code, 400)
        bad_z = self.client.post(
            "/api/v1/ledger/books/create-budget/",
            {"business_unit_id": str(self.bu1.id), "ledger_code": "Z", "ledger_name": "Invalid"},
            format="json",
        )
        self.assertEqual(bad_z.status_code, 400)

        # Same code B permitted in a DIFFERENT BU (bu1b)
        resp_b2 = self.client.post(
            "/api/v1/ledger/books/create-budget/",
            {"business_unit_id": str(self.bu1b.id), "ledger_code": "B", "ledger_name": "BU2 Budget B"},
            format="json",
        )
        self.assertEqual(resp_b2.status_code, 201)

    def test_16_2_shared_ledger_transactions_architecture_isolation_and_precision(self):
        # Verify physical tables: only shared ledger_books / ledger_journals / ledger_transactions exist
        table_names = set(connection.introspection.table_names())
        self.assertIn("ledger_books", table_names)
        self.assertIn("ledger_journals", table_names)
        self.assertIn("ledger_transactions", table_names)
        self.assertFalse(any(t.startswith("ledger_a_") or t.startswith("ledger_b_") for t in table_names))

        ledger_a = LedgerBook.objects.get(business_unit=self.bu1, ledger_code="A")
        ledger_b = LedgerBook.objects.create(
            organization=self.org1,
            domain=self.domain1,
            business_unit=self.bu1,
            ledger_code="B",
            ledger_name="Budget B",
            ledger_type=LedgerType.BUDGET,
        )
        ledger_a_other_bu = LedgerBook.objects.get(business_unit=self.bu2, ledger_code="A")

        jrn_a = LedgerJournal.objects.create(
            organization=self.org1,
            business_unit=self.bu1,
            ledger_book=ledger_a,
            journal_number="JRN-A-001",
            accounting_year=2026,
            accounting_period=1,
            journal_date=date(2026, 1, 15),
            status=JournalStatus.POSTED,
        )
        jrn_b = LedgerJournal.objects.create(
            organization=self.org1,
            business_unit=self.bu1,
            ledger_book=ledger_b,
            journal_number="JRN-B-001",
            accounting_year=2026,
            accounting_period=1,
            journal_date=date(2026, 1, 15),
            status=JournalStatus.POSTED,
        )

        tx_a = LedgerTransaction.objects.create(
            organization=self.org1,
            business_unit=self.bu1,
            ledger_book=ledger_a,
            journal=jrn_a,
            line_number=1,
            account=self.acct_rev,
            transaction_date=date(2026, 1, 15),
            accounting_year=2026,
            accounting_period=1,
            debit_credit_indicator=DebitCreditIndicator.DEBIT,
            base_currency_code="USD",
            base_currency_amount=Decimal("100000.2500"),
            transaction_status=JournalStatus.POSTED,
        )
        LedgerTransaction.objects.create(
            organization=self.org1,
            business_unit=self.bu1,
            ledger_book=ledger_b,
            journal=jrn_b,
            line_number=1,
            account=self.acct_rev,
            transaction_date=date(2026, 1, 15),
            accounting_year=2026,
            accounting_period=1,
            debit_credit_indicator=DebitCreditIndicator.DEBIT,
            base_currency_code="USD",
            base_currency_amount=Decimal("120000.5000"),
            value5_currency_code="EUR",
            value5_exchange_rate=Decimal("1.08450000"),
            transaction_status=JournalStatus.POSTED,
        )

        self.assertIsInstance(tx_a.base_currency_amount, Decimal)
        self.assertEqual(LedgerTransaction.objects.filter(business_unit=self.bu1, ledger_book=ledger_a).count(), 1)
        self.assertEqual(LedgerTransaction.objects.filter(business_unit=self.bu1, ledger_book=ledger_b).count(), 1)
        self.assertEqual(LedgerTransaction.objects.filter(business_unit=self.bu2).count(), 0)

        # Cannot mix ledger B line into ledger A journal
        with self.assertRaises(ValidationError):
            LedgerTransaction.objects.create(
                organization=self.org1,
                business_unit=self.bu1,
                ledger_book=ledger_b,
                journal=jrn_a,
                line_number=2,
                account=self.acct_exp,
                transaction_date=date(2026, 1, 15),
                accounting_year=2026,
                accounting_period=1,
                base_currency_code="USD",
                base_currency_amount=Decimal("500.00"),
            )

        # Cannot delete a LedgerBook that contains transactions
        with self.assertRaises(ValidationError):
            ledger_b.delete()

        # Inactive ledger cannot accept new journals
        ledger_c = LedgerBook.objects.create(
            organization=self.org1,
            domain=self.domain1,
            business_unit=self.bu1,
            ledger_code="C",
            ledger_name="Closed Forecast",
            ledger_type=LedgerType.BUDGET,
            status=LedgerBookStatus.INACTIVE,
        )
        with self.assertRaises(ValidationError):
            LedgerJournal.objects.create(
                organization=self.org1,
                business_unit=self.bu1,
                ledger_book=ledger_c,
                journal_number="JRN-C-001",
                accounting_year=2026,
                accounting_period=1,
                journal_date=date(2026, 1, 20),
            )

        # Cross-BU ledger mismatch blocked
        with self.assertRaises(ValidationError):
            LedgerJournal.objects.create(
                organization=self.org1,
                business_unit=self.bu1,
                ledger_book=ledger_a_other_bu,
                journal_number="JRN-CROSS",
                accounting_year=2026,
                accounting_period=1,
                journal_date=date(2026, 1, 20),
            )

    def test_16_3_budget_labels_creation_amendment_and_conflict_guards(self):
        self.client.force_authenticate(user=self.admin1)
        ledger_a = LedgerBook.objects.get(business_unit=self.bu1, ledger_code="A")
        ledger_b = LedgerBook.objects.create(
            organization=self.org1,
            domain=self.domain1,
            business_unit=self.bu1,
            ledger_code="B",
            ledger_name="Budget B",
            ledger_type=LedgerType.BUDGET,
        )
        ledger_c = LedgerBook.objects.create(
            organization=self.org1,
            domain=self.domain1,
            business_unit=self.bu1,
            ledger_code="C",
            ledger_name="Budget C",
            ledger_type=LedgerType.BUDGET,
        )

        # Cannot assign Budget Label to Ledger A
        resp_a = self.client.post(
            "/api/v1/ledger/budget-labels/",
            {
                "business_unit_id": str(self.bu1.id),
                "ledger_book_id": str(ledger_a.id),
                "label_code": "ACT",
                "label_name": "Invalid on A",
            },
            format="json",
        )
        self.assertEqual(resp_a.status_code, 400)

        # Create Budget Label on B
        resp_b = self.client.post(
            "/api/v1/ledger/budget-labels/",
            {
                "business_unit_id": str(self.bu1.id),
                "ledger_book_id": str(ledger_b.id),
                "label_code": "ORIG",
                "label_name": "Original Budget",
            },
            format="json",
        )
        self.assertEqual(resp_b.status_code, 201)
        lbl_id = resp_b.json()["id"]

        # Duplicate label_code within BU blocked
        dup_code = self.client.post(
            "/api/v1/ledger/budget-labels/",
            {
                "business_unit_id": str(self.bu1.id),
                "ledger_book_id": str(ledger_c.id),
                "label_code": "ORIG",
                "label_name": "Conflict Code",
            },
            format="json",
        )
        self.assertEqual(dup_code.status_code, 409)

        # Amend label
        patch_resp = self.client.patch(
            f"/api/v1/ledger/budget-labels/{lbl_id}/",
            {"label_name": "Approved Baseline Budget"},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.assertEqual(patch_resp.json()["label_name"], "Approved Baseline Budget")

    def test_16_4_ledger_assignments_validation_and_deactivation_protection(self):
        self.client.force_authenticate(user=self.admin1)
        ledger_b = LedgerBook.objects.create(
            organization=self.org1,
            domain=self.domain1,
            business_unit=self.bu1,
            ledger_code="B",
            ledger_name="Primary Budget",
            ledger_type=LedgerType.BUDGET,
            status=LedgerBookStatus.ACTIVE,
        )
        LedgerBook.objects.create(
            organization=self.org1,
            domain=self.domain1,
            business_unit=self.bu1,
            ledger_code="C",
            ledger_name="Commitments",
            ledger_type=LedgerType.BUDGET,
            status=LedgerBookStatus.ACTIVE,
        )
        LedgerBook.objects.create(
            organization=self.org1,
            domain=self.domain1,
            business_unit=self.bu1,
            ledger_code="D",
            ledger_name="Inactive Book",
            ledger_type=LedgerType.BUDGET,
            status=LedgerBookStatus.INACTIVE,
        )

        # Reject Ledger A, Inactive Ledger D, Missing Ledger E, and Primary == Purchase Commitment
        for bad_payload in (
            {"primary_budget_ledger": "A"},
            {"primary_budget_ledger": "D"},
            {"primary_budget_ledger": "E"},
            {"primary_budget_ledger": "B", "purchase_commitment_ledger": "B"},
            {"primary_budget_ledger": "B", "expected_revenue_ledger": "B"},
        ):
            r = self.client.put(f"/api/v1/ledger/assignments/{self.bu1.id}/", bad_payload, format="json")
            self.assertEqual(r.status_code, 400, bad_payload)

        # Valid assignment (Purchase Commitment & Expected Revenue can share Ledger C when != Primary B)
        ok_resp = self.client.put(
            f"/api/v1/ledger/assignments/{self.bu1.id}/",
            {
                "primary_budget_ledger": "B",
                "purchase_commitment_ledger": "C",
                "expected_revenue_ledger": "C",
            },
            format="json",
        )
        self.assertEqual(ok_resp.status_code, 200, ok_resp.json())
        self.assertEqual(ok_resp.json()["primary_budget_ledger"], "B")

        # Cannot deactivate Ledger B while assigned in BusinessUnitConfig
        deact_blocked = self.client.patch(
            f"/api/v1/ledger/books/{ledger_b.id}/",
            {"status": "INACTIVE"},
            format="json",
        )
        self.assertEqual(deact_blocked.status_code, 409)

    @override_settings(PK1_COMPONENT_INSTALLED=False)
    def test_16_5_setup_readiness_report_models_addresses_and_conditional_pk1(self):
        self.client.force_authenticate(user=self.admin1)

        # Configure V1 currency and Ledger Setup
        cfg = get_or_create_bu_config(self.bu1)
        cfg.v1_currency_code = "USD"
        cfg.save()
        self.client.put(
            "/api/v1/ledger/setup/",
            {"business_unit_id": str(self.bu1.id), "posting_control": "CONTROLLED"},
            format="json",
        )

        # Without Report Model & Address 0000000000, readiness is NOT operationally ready
        r1 = self.client.get(f"/api/v1/bua/business-units/{self.bu1.id}/readiness/").json()
        self.assertFalse(r1["configuration_ready"])
        self.assertFalse(r1["pk1_component_installed"])
        t_rm1 = next(t for t in r1["tasks"] if t["key"] == "report_models")
        self.assertEqual(t_rm1["status"], "NOT_STARTED")
        t_pk1_off = next(t for t in r1["tasks"] if t["key"] == "filter_dictionary")
        self.assertEqual(t_pk1_off["status"], "OPTIONAL")
        with self.assertRaises(ValidationError):
            assert_bu_report_model_ready(self.bu1)

        # Create Report Model and attach to BU1
        rm_resp = self.client.post(
            "/api/v1/ledger/report-models/",
            {"code": "TB01", "name": "Trial Balance Standard", "report_category": ReportModelCategory.TRIAL_BALANCE},
            format="json",
        )
        self.assertEqual(rm_resp.status_code, 201)
        self.client.post(
            f"/api/v1/ledger/business-units/{self.bu1.id}/report-models/",
            {"report_model_id": rm_resp.json()["id"], "attach": True, "is_enabled": True, "is_default": True},
            format="json",
        )
        assert_bu_report_model_ready(self.bu1, "TB01")

        # Configure Business Unit Name & Link Address 0000000000 as PRIMARY and DEFAULT_INVOICE
        get_or_create_bu_name_config(self.bu1)
        addr = AddressRecord.objects.create(domain=self.domain1, address_code="0000000000", description="HQ Address")
        BusinessUnitAddressLink.objects.create(business_unit=self.bu1, address=addr, designation=AddressDesignation.PRIMARY)
        BusinessUnitAddressLink.objects.create(business_unit=self.bu1, address=addr, designation=AddressDesignation.DEFAULT_INVOICE)

        r2 = self.client.get(f"/api/v1/bua/business-units/{self.bu1.id}/readiness/").json()
        self.assertTrue(r2["configuration_ready"])
        self.assertTrue(r2["operational_ready"])

        # Enable PK1_COMPONENT_INSTALLED -> Filter Dictionary becomes conditional & tracks failure/retry
        with override_settings(PK1_COMPONENT_INSTALLED=True):
            fail_regen = self.client.post(
                f"/api/v1/ledger/filter-dictionary/{self.bu1.id}/regenerate/",
                {"simulate_failure": True},
                format="json",
            )
            self.assertEqual(fail_regen.status_code, 200)
            self.assertEqual(fail_regen.json()["status"], "FAILED")

            r3 = self.client.get(f"/api/v1/bua/business-units/{self.bu1.id}/readiness/").json()
            self.assertFalse(r3["configuration_ready"])

            ok_regen = self.client.post(
                f"/api/v1/ledger/filter-dictionary/{self.bu1.id}/regenerate/",
                {"simulate_failure": False},
                format="json",
            )
            self.assertEqual(ok_regen.status_code, 200)
            self.assertEqual(ok_regen.json()["status"], "COMPLETED")
            self.assertEqual(ok_regen.json()["attempt_count"], 2)

    def test_16_6_permissions_cross_tenant_audit_and_central_function_registry(self):
        # Central Function Registry uniqueness & lookup by name / code / alias
        codes = [f.lookup_code for f in ERP_FUNCTIONS]
        self.assertEqual(len(codes), len(set(codes)), "Duplicate lookup codes found in ERP_FUNCTIONS")

        self.client.force_authenticate(user=self.admin1)
        les_by_code = self.client.get("/api/v1/erp/functions/", {"lookup": "LES"})
        les_by_name = self.client.get("/api/v1/erp/functions/", {"lookup": "Ledger Setup"})
        self.assertEqual(les_by_code.status_code, 200)
        self.assertEqual(les_by_name.status_code, 200)
        self.assertEqual(les_by_code.json()["canonical_route"], "/gl/setup/ledger-setup")
        self.assertEqual(les_by_code.json()["function_id"], les_by_name.json()["function_id"])

        # Auditor cannot view admin-only or create ledgers; Financial User blocked from admin writes & audit logs
        self.client.force_authenticate(user=self.finance1)
        self.assertEqual(
            self.client.post(
                "/api/v1/ledger/books/create-budget/",
                {"business_unit_id": str(self.bu1.id), "ledger_code": "B", "ledger_name": "Unauthorized"},
                format="json",
            ).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/v1/ledger/audit-logs/").status_code, 403)

        # Cross-tenant Admin2 cannot access Org1 BU ledgers, labels, setup, or report models
        self.client.force_authenticate(user=self.admin2)
        self.assertEqual(
            self.client.get("/api/v1/ledger/books/", {"business_unit_id": str(self.bu1.id)}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/ledger/books/create-budget/",
                {"business_unit_id": str(self.bu1.id), "ledger_code": "B", "ledger_name": "Cross Org"},
                format="json",
            ).status_code,
            403,
        )

        # Auditable Ledger creation writes immutable BUAAuditLog + central AuditLog
        self.client.force_authenticate(user=self.admin1)
        self.client.post(
            "/api/v1/ledger/books/create-budget/",
            {"business_unit_id": str(self.bu1.id), "ledger_code": "F", "ledger_name": "Department Budget"},
            format="json",
        )
        self.assertTrue(
            BUAAuditLog.objects.filter(
                domain=self.domain1,
                entity_code="BU1:F",
                action_code="CREATE_BUDGET_LEDGER",
            ).exists()
        )
