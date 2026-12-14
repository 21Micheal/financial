"""
bua/tests_stage1.py

Automated integration & model tests for Phase 6 Extension — Stage 1:
  - Business Unit Name (BUN) configuration, short heading defaults, lookup code search & uniqueness
  - Reusable Payment Terms Group & Payment/Receipt Method master data rules
  - Business Unit Address Setup (0000000000 primary convention, separate Default Invoice Address, audit)
  - Dedicated Amend Business Unit Group Name preserving PK & BU relationships
  - Multi-tenant isolation & role enforcement
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role
from bua.models import (
    AddressDesignation,
    AddressRecord,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    ConnectionStatus,
    GroupType,
    PaymentMethod,
    PaymentMethodDirection,
    PaymentTermsGroup,
    SetupStatus,
)
from bua.services import get_or_create_domain_for_organization
from licensing.models import ClientOrganization

User = get_user_model()


class BUAStage1IdentityAndAddressTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.org_a = ClientOrganization.objects.create(
            name="Acme Industries",
            code="ACME1",
            contact_email="ops@acme.test",
        )
        self.org_b = ClientOrganization.objects.create(
            name="Beta Holdings",
            code="BETA1",
            contact_email="ops@beta.test",
        )
        self.domain_a = get_or_create_domain_for_organization(self.org_a)
        self.domain_b = get_or_create_domain_for_organization(self.org_b)

        self.admin_a = User.objects.create_user(
            email="admin@acme.test",
            password="secret-pass-123",
            first_name="Alice",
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
        self.admin_b = User.objects.create_user(
            email="admin@beta.test",
            password="secret-pass-123",
            first_name="Bob",
            last_name="Admin",
            role=Role.ADMIN,
            organization=self.org_b,
        )

        self.grp_a1 = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="LIVE-A",
            name="Primary Live Group",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.grp_a2 = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="STORE-A",
            name="Secondary Store Group",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )
        self.grp_b = BusinessUnitGroup.objects.create(
            domain=self.domain_b,
            code="LIVE-B",
            name="Beta Live Group",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )

        self.bu_a1 = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.grp_a1,
            code="HQ1",
            name="Acme Headquarters",
            description="Acme International Headquarters Division",
            connection_status=ConnectionStatus.ONLINE,
            setup_status=SetupStatus.READY,
        )
        self.bu_a2 = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.grp_a1,
            code="OPS",
            name="Acme Operations",
            connection_status=ConnectionStatus.ONLINE,
            setup_status=SetupStatus.INCOMPLETE,
        )
        self.bu_b = BusinessUnit.objects.create(
            domain=self.domain_b,
            group=self.grp_b,
            code="HQ1",
            name="Beta Headquarters",
            connection_status=ConnectionStatus.ONLINE,
            setup_status=SetupStatus.READY,
        )

    def test_bun_short_heading_default_lookup_uniqueness_and_search(self):
        self.client.force_authenticate(user=self.admin_a)

        # Save BUN leaving short_heading empty -> auto-defaults from description; syncs name/description
        r_save = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_a1.id}/name-and-addresses/",
            {
                "bun": {
                    "description": "Acme Global Manufacturing & Treasury Entity",
                    "lookup_code": "ACME-HQ",
                    "short_heading": "",
                    "email": "treasury@acme.test",
                    "web_url": "https://treasury.acme.test",
                }
            },
            format="json",
        )
        self.assertEqual(r_save.status_code, 200, r_save.data)
        self.assertEqual(r_save.data["lookup_code"], "ACME-HQ")
        self.assertEqual(r_save.data["short_heading"], "Acme Global Manufacturing & Tr")

        self.bu_a1.refresh_from_db()
        self.assertEqual(self.bu_a1.description, "Acme Global Manufacturing & Treasury Entity")
        self.assertEqual(self.bu_a1.name, "Acme Global Manufacturing & Treasury Entity")

        # Duplicate lookup_code inside the same Domain -> 409 Conflict
        r_dup = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_a2.id}/name-and-addresses/",
            {"bun": {"lookup_code": "acme-hq"}},
            format="json",
        )
        self.assertEqual(r_dup.status_code, 409)

        # Same lookup_code is allowed in a separate organization's Domain
        self.client.force_authenticate(user=self.admin_b)
        r_other_org = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_b.id}/name-and-addresses/",
            {"bun": {"lookup_code": "ACME-HQ"}},
            format="json",
        )
        self.assertEqual(r_other_org.status_code, 200, r_other_org.data)

        # Searchable by lookup_code in BUA Dashboard
        self.client.force_authenticate(user=self.admin_a)
        r_search = self.client.get("/api/v1/bua/dashboard/", {"search": "ACME-HQ"})
        self.assertEqual(r_search.status_code, 200)
        found_codes = [
            u["code"]
            for grp in r_search.data["groups"]
            for u in grp["business_units"]
        ]
        self.assertEqual(found_codes, ["HQ1"])

        # Invalid email and URL rejected
        r_bad = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_a1.id}/name-and-addresses/",
            {"bun": {"email": "not-an-email", "web_url": "ftp-broken"}},
            format="json",
        )
        self.assertEqual(r_bad.status_code, 400)

    def test_payment_terms_and_method_direction_validation(self):
        self.client.force_authenticate(user=self.admin_a)

        r_ptg = self.client.post(
            "/api/v1/bua/payment-terms-groups/",
            {"code": "NET30", "name": "Net 30 Days", "net_days": 30},
            format="json",
        )
        self.assertEqual(r_ptg.status_code, 201, r_ptg.data)
        ptg_id = r_ptg.data["id"]

        r_pay_only = self.client.post(
            "/api/v1/bua/payment-methods/",
            {"code": "ACH-OUT", "name": "Supplier ACH", "direction": PaymentMethodDirection.PAYMENT},
            format="json",
        )
        self.assertEqual(r_pay_only.status_code, 201)
        pay_only_id = r_pay_only.data["id"]

        r_rcpt_only = self.client.post(
            "/api/v1/bua/payment-methods/",
            {"code": "DD-IN", "name": "Customer Direct Debit", "direction": PaymentMethodDirection.RECEIPT},
            format="json",
        )
        self.assertEqual(r_rcpt_only.status_code, 201)
        rcpt_only_id = r_rcpt_only.data["id"]

        # Reject Receipt-only method for Preferred Payment Method
        r_bad_pay = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_a1.id}/name-and-addresses/",
            {"bun": {"preferred_payment_method_id": rcpt_only_id}},
            format="json",
        )
        self.assertEqual(r_bad_pay.status_code, 400)

        # Reject Payment-only method for Payment Receipt Method
        r_bad_rcpt = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_a1.id}/name-and-addresses/",
            {"bun": {"payment_receipt_method_id": pay_only_id}},
            format="json",
        )
        self.assertEqual(r_bad_rcpt.status_code, 400)

        # Valid assignment persists and returns informational note
        r_ok = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_a1.id}/name-and-addresses/",
            {
                "bun": {
                    "payment_terms_group_id": ptg_id,
                    "preferred_payment_method_id": pay_only_id,
                    "payment_receipt_method_id": rcpt_only_id,
                }
            },
            format="json",
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.data)
        self.assertEqual(r_ok.data["payment_terms_group_code"], "NET30")
        self.assertEqual(r_ok.data["preferred_payment_method_code"], "ACH-OUT")
        self.assertEqual(r_ok.data["payment_receipt_method_code"], "DD-IN")
        self.assertIn("Informational at the Business Unit level", r_ok.data["payment_terms_informational_note"])

    def test_address_setup_0000000000_invoice_sync_tenant_isolation_and_audit(self):
        self.client.force_authenticate(user=self.admin_a)

        # Create primary BU convention address 0000000000 and separate invoice/registered addresses
        r_prim = self.client.post(
            "/api/v1/bua/addresses/",
            {
                "address_code": "0000000000",
                "description": "Acme Primary Campus",
                "contact_name": "John Controller",
                "line_1": "100 Enterprise Way",
                "city": "Nairobi",
                "country": "Kenya",
                "telephone": "+254700111222",
                "email": "hq@acme.test",
            },
            format="json",
        )
        self.assertEqual(r_prim.status_code, 201, r_prim.data)
        self.assertEqual(r_prim.data["address_code"], "0000000000")

        # Duplicate 0000000000 in same Domain is blocked
        r_dup = self.client.post(
            "/api/v1/bua/addresses/",
            {"address_code": "0000000000", "description": "Duplicate Primary"},
            format="json",
        )
        self.assertEqual(r_dup.status_code, 409)

        r_inv1 = self.client.post(
            "/api/v1/bua/addresses/",
            {"address_code": "INV-01", "description": "Accounts Billing Box", "city": "Nairobi"},
            format="json",
        )
        self.assertEqual(r_inv1.status_code, 201)

        r_inv2 = self.client.post(
            "/api/v1/bua/addresses/",
            {"address_code": "INV-02", "description": "Regional Billing Desk", "city": "Mombasa"},
            format="json",
        )
        self.assertEqual(r_inv2.status_code, 201)

        # Link primary 0000000000 and separate default invoice INV-01
        r_link = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_a1.id}/name-and-addresses/",
            {
                "bun": {"invoice_address_id": r_inv1.data["id"]},
                "address_links": [
                    {"designation": AddressDesignation.PRIMARY, "address_code": "0000000000"},
                    {"designation": AddressDesignation.REGISTERED, "address_id": r_prim.data["id"]},
                ],
            },
            format="json",
        )
        self.assertEqual(r_link.status_code, 200, r_link.data)
        self.assertEqual(r_link.data["invoice_address_code"], "INV-01")
        linked_by_role = {x["designation"]: x["address_code"] for x in r_link.data["address_links"]}
        self.assertEqual(linked_by_role["PRIMARY"], "0000000000")
        self.assertEqual(linked_by_role["DEFAULT_INVOICE"], "INV-01")
        self.assertEqual(linked_by_role["REGISTERED"], "0000000000")

        # Change Default Invoice Address -> previous & new values recorded in BUAAuditLog
        r_change_inv = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_a1.id}/name-and-addresses/",
            {"bun": {"invoice_address_id": r_inv2.data["id"]}},
            format="json",
        )
        self.assertEqual(r_change_inv.status_code, 200)
        audit_entry = (
            BUAAuditLog.objects.filter(
                domain=self.domain_a,
                entity_id=str(self.bu_a1.id),
                action_code="AMEND_BU_ADDRESS",
            )
            .order_by("-occurred_at")
            .first()
        )
        self.assertIsNotNone(audit_entry)
        self.assertEqual(audit_entry.previous_values.get("invoice_address_code"), "INV-01")
        self.assertEqual(audit_entry.new_values.get("invoice_address_code"), "INV-02")

        # Cross-tenant isolation: Org B cannot assign Org A's address or read it via Detail endpoint
        addr_b = AddressRecord.objects.create(domain=self.domain_b, address_code="0000000000", description="Beta HQ")
        r_cross = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_a1.id}/name-and-addresses/",
            {"bun": {"invoice_address_id": str(addr_b.id)}},
            format="json",
        )
        self.assertEqual(r_cross.status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/bua/addresses/{addr_b.id}/").status_code, 403)

        # Non-admin user cannot mutate BUN / Addresses
        self.client.force_authenticate(user=self.finance_a)
        self.assertEqual(
            self.client.post(
                "/api/v1/bua/addresses/",
                {"address_code": "FIN-TEST", "description": "Blocked"},
                format="json",
            ).status_code,
            403,
        )

    def test_rename_group_preserves_pk_attached_units_and_audits(self):
        self.client.force_authenticate(user=self.admin_a)
        original_id = str(self.grp_a1.id)
        original_code = self.grp_a1.code

        # Conflict with existing group name in same Domain -> 409
        r_conflict = self.client.post(
            f"/api/v1/bua/groups/{self.grp_a1.id}/rename/",
            {"new_name": self.grp_a2.name},
            format="json",
        )
        self.assertEqual(r_conflict.status_code, 409)

        # Valid rename
        r_ok = self.client.post(
            f"/api/v1/bua/groups/{self.grp_a1.id}/rename/",
            {"new_name": "Global Production Operations", "comment": "Annual rebrand"},
            format="json",
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.data)
        self.assertEqual(r_ok.data["id"], original_id)
        self.assertEqual(r_ok.data["code"], original_code)
        self.assertEqual(r_ok.data["name"], "Global Production Operations")
        self.assertEqual(r_ok.data["action_code"], "RENAMED_GROUP")

        self.grp_a1.refresh_from_db()
        self.assertEqual(self.grp_a1.business_units.count(), 2)
        self.assertTrue(
            BUAAuditLog.objects.filter(
                domain=self.domain_a,
                entity_id=original_id,
                action_code="RENAMED_GROUP",
            ).exists()
        )

        # Non-admin & cross-tenant rename blocked
        self.client.force_authenticate(user=self.finance_a)
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/groups/{self.grp_a1.id}/rename/",
                {"new_name": "Unauthorized"},
                format="json",
            ).status_code,
            403,
        )
        self.client.force_authenticate(user=self.admin_b)
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/groups/{self.grp_a1.id}/rename/",
                {"new_name": "CrossTenant"},
                format="json",
            ).status_code,
            403,
        )
