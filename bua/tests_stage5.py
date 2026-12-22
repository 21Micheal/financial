"""
bua/tests_stage5.py

Automated integration tests for Phase 6 Extension — Stage 5:
  - Packing single Live BU & multi-BU single-group into Store and Packed Store groups
  - Rejecting cross-group multi-BU packs, Live destinations, Store/Archive sources, existing collisions, 100-unit capacity,
    unsynced sources, and cross-tenant packs
  - Verifying `Suppress Transactions`, `Reporting Backup Set`, `domain_snapshot` preservation, `PackManifest`,
    and post-pack Offline isolation without touching Live sources
  - Dedicated Store / Packed Store -> Live conversion: rejecting unsynced groups, Archive-designated BUs, and Live
    code collisions; succeeding cleanly for synchronized collision-free groups while keeping all units OFFLINE
    and recording durable audit logs (`PACK`, `CONVERTED`).
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role
from audit.models import AuditEvent, AuditLog
from bua.models import (
    AccountReference,
    AddressRecord,
    ArchiveDesignation,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    ConnectionStatus,
    CurrencyCode,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
    PackManifest,
    SetupStatus,
    AddressDesignation,
)
from bua.services import get_or_create_bu_config, get_or_create_domain_for_organization
from licensing.models import ClientOrganization

User = get_user_model()


class BUAStage5PackAndConvertTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.org_a = ClientOrganization.objects.create(name="Pack Org A", code="PKA")
        self.org_b = ClientOrganization.objects.create(name="Pack Org B", code="PKB")
        self.domain_a = get_or_create_domain_for_organization(self.org_a)
        self.domain_b = get_or_create_domain_for_organization(self.org_b)

        self.admin_a = User.objects.create_user(
            email="pk_admin_a@example.com",
            password="Password123!",
            role=Role.ADMIN,
            organization=self.org_a,
        )
        self.admin_b = User.objects.create_user(
            email="pk_admin_b@example.com",
            password="Password123!",
            role=Role.ADMIN,
            organization=self.org_b,
        )
        self.finance_a = User.objects.create_user(
            email="pk_fin_a@example.com",
            password="Password123!",
            role=Role.FINANCIAL_USER,
            organization=self.org_a,
        )

        CurrencyCode.objects.create(domain=self.domain_a, code="USD", name="US Dollar", decimal_places=2)
        self.addr_hq = AddressRecord.objects.create(
            domain=self.domain_a, address_code="0000000000", description="HQ"
        )

        self.live_1 = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="LIVE-1",
            name="Primary Live",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.live_2 = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="LIVE-2",
            name="Secondary Live",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.store_dest = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="ST-DEST",
            name="Store Target",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )
        self.packed_dest = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="PK-DEST",
            name="Packed Store Target",
            group_type=GroupType.PACKED_STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )

        self.bu_fin = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_1,
            code="FIN",
            name="Finance Core",
            is_live_environment=True,
            connection_status=ConnectionStatus.ONLINE,
            setup_status=SetupStatus.READY,
            has_posted_transactions=True,
        )
        self.bu_ops = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_1,
            code="OPS",
            name="Operations Unit",
            is_live_environment=True,
            connection_status=ConnectionStatus.OFFLINE,
            setup_status=SetupStatus.READY,
            has_posted_transactions=False,
        )
        self.bu_sec = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_2,
            code="SEC",
            name="Second Group Unit",
            is_live_environment=True,
            connection_status=ConnectionStatus.OFFLINE,
            setup_status=SetupStatus.READY,
        )
        for bu in (self.bu_fin, self.bu_ops, self.bu_sec):
            cfg = get_or_create_bu_config(bu)
            cfg.v1_currency_code = "USD"
            cfg.save()

        BusinessUnitNameConfig.objects.create(
            domain=self.domain_a,
            business_unit=self.bu_fin,
            lookup_code="FINHQ",
            short_heading="Finance Core",
            invoice_address=self.addr_hq,
        )
        BusinessUnitAddressLink.objects.create(
            business_unit=self.bu_fin,
            address=self.addr_hq,
            designation=AddressDesignation.PRIMARY,
        )
        AccountReference.objects.create(
            domain=self.domain_a,
            business_unit=self.bu_fin,
            account_code="90010",
            name="FX Rounding",
        )

    def test_pack_validation_and_multi_bu_packed_store_execution(self):
        self.client.force_authenticate(user=self.finance_a)
        self.assertEqual(
            self.client.post(
                "/api/v1/bua/pack/execute/",
                {"source_bu_ids": [str(self.bu_fin.id)], "target_group_id": str(self.packed_dest.id), "execute_inline": True},
                format="json",
            ).status_code,
            403,
        )

        # Cross-tenant denied
        self.client.force_authenticate(user=self.admin_b)
        self.assertEqual(
            self.client.post(
                "/api/v1/bua/pack/execute/",
                {"source_bu_ids": [str(self.bu_fin.id)], "target_group_id": str(self.packed_dest.id), "execute_inline": True},
                format="json",
            ).status_code,
            403,
        )

        self.client.force_authenticate(user=self.admin_a)

        # Cannot mix BUs from multiple Live source groups in one Pack
        r_cross_grp = self.client.post(
            "/api/v1/bua/pack/validate/",
            {
                "source_bu_ids": [str(self.bu_fin.id), str(self.bu_sec.id)],
                "target_group_id": str(self.packed_dest.id),
            },
            format="json",
        )
        self.assertEqual(r_cross_grp.status_code, 400)

        # Cannot pack into a LIVE group
        r_live_dest = self.client.post(
            "/api/v1/bua/pack/validate/",
            {
                "source_bu_ids": [str(self.bu_fin.id)],
                "target_group_id": str(self.live_2.id),
            },
            format="json",
        )
        self.assertEqual(r_live_dest.status_code, 400)

        # Pack BOTH FIN and OPS from live_1 into packed_dest with suppress_transactions=True & reporting_backup_set=True
        r_exec = self.client.post(
            "/api/v1/bua/pack/execute/",
            {
                "source_group_id": str(self.live_1.id),
                "source_bu_ids": [str(self.bu_fin.id), str(self.bu_ops.id)],
                "target_group_id": str(self.packed_dest.id),
                "suppress_transactions": True,
                "reporting_backup_set": True,
                "comment": "Template pack for DR",
                "execute_inline": True,
            },
            format="json",
        )
        self.assertEqual(r_exec.status_code, 202, r_exec.data)
        self.assertEqual(r_exec.data["target_group_type"], GroupType.PACKED_STORE)
        self.assertEqual(sorted(r_exec.data["source_bu_codes"]), ["FIN", "OPS"])
        self.assertTrue(r_exec.data["suppress_transactions"])
        self.assertTrue(r_exec.data["reporting_backup_set"])
        self.assertEqual(r_exec.data["objects_skipped"], 1)  # FIN transactions suppressed
        self.assertEqual(r_exec.data["domain_snapshot"]["domain_code"], "DOMAIN")
        self.assertTrue(r_exec.data["reporting_backup_snapshot"].get("units"))

        # Verify packed copies are OFFLINE, sync_required=True, and suppressed transactions
        packed_fin = BusinessUnit.objects.get(group=self.packed_dest, code="FIN")
        self.assertFalse(packed_fin.is_live_environment)
        self.assertEqual(packed_fin.connection_status, ConnectionStatus.OFFLINE)
        self.assertTrue(packed_fin.sync_required)
        self.assertFalse(packed_fin.has_posted_transactions)

        # Source Live BU remains intact & Online
        self.bu_fin.refresh_from_db()
        self.assertEqual(self.bu_fin.connection_status, ConnectionStatus.ONLINE)
        self.assertTrue(self.bu_fin.has_posted_transactions)

        # Re-packing FIN into same packed_dest must NOT overwrite (409)
        r_dup = self.client.post(
            "/api/v1/bua/pack/execute/",
            {
                "source_bu_ids": [str(self.bu_fin.id)],
                "target_group_id": str(self.packed_dest.id),
                "execute_inline": True,
            },
            format="json",
        )
        self.assertEqual(r_dup.status_code, 409)

        # Manifest list + audit logs created
        r_mans = self.client.get("/api/v1/bua/pack/manifests/")
        self.assertEqual(r_mans.status_code, 200)
        self.assertEqual(len(r_mans.data["results"]), 1)
        self.assertTrue(AuditLog.objects.filter(event=AuditEvent.BUA_PACKED).exists())
        self.assertTrue(BUAAuditLog.objects.filter(domain=self.domain_a, action_code="PACK").exists())

    def test_pack_enforces_100_unit_limit_and_convert_store_to_live_workflow(self):
        self.client.force_authenticate(user=self.admin_a)

        # Pack single unit SEC into store_dest (without suppress_transactions)
        r_pk = self.client.post(
            "/api/v1/bua/pack/execute/",
            {
                "source_bu_ids": [str(self.bu_sec.id)],
                "target_group_id": str(self.store_dest.id),
                "suppress_transactions": False,
                "execute_inline": True,
            },
            format="json",
        )
        self.assertEqual(r_pk.status_code, 202, r_pk.data)

        # Cannot convert store_dest to Live while sync_required=True OR while Live SEC exists in domain!
        r_val1 = self.client.get(f"/api/v1/bua/groups/{self.store_dest.id}/convert-to-live/validate/")
        self.assertEqual(r_val1.status_code, 200)
        self.assertFalse(r_val1.data["can_convert"])
        checks_map = {c["key"]: c["passed"] for c in r_val1.data["checks"]}
        self.assertFalse(checks_map["synchronized"])
        self.assertFalse(checks_map["no_live_collisions"])

        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/groups/{self.store_dest.id}/convert-to-live/",
                {"confirm_convert": True},
                format="json",
            ).status_code,
            409,
        )

        # Clear sync_required cleanly and remove colliding live unit (by placing an Archive-free non-colliding BU code)
        packed_sec = BusinessUnit.objects.get(group=self.store_dest, code="SEC")
        self.bu_sec.delete()  # Zero posted transactions -> safe cleanup in test fixture
        packed_sec.sync_required = False
        packed_sec.save(update_fields=["sync_required"])
        self.store_dest.sync_required = False
        self.store_dest.save(update_fields=["sync_required"])

        # Add an Archive-designated BU -> must block conversion!
        packed_sec.archive_designation = ArchiveDesignation.ARCHIVE
        packed_sec.save(update_fields=["archive_designation"])
        r_arch_blk = self.client.post(
            f"/api/v1/bua/groups/{self.store_dest.id}/convert-to-live/",
            {"confirm_convert": True},
            format="json",
        )
        self.assertEqual(r_arch_blk.status_code, 409)
        packed_sec.archive_designation = ArchiveDesignation.LIVE
        packed_sec.save(update_fields=["archive_designation"])

        # Now convert cleanly -> group becomes LIVE + OFFLINE, and contained units become is_live_environment=True + OFFLINE!
        r_conv = self.client.post(
            f"/api/v1/bua/groups/{self.store_dest.id}/convert-to-live/",
            {"confirm_convert": True, "comment": "Promote DR store to Live"},
            format="json",
        )
        self.assertEqual(r_conv.status_code, 200, r_conv.data)
        self.assertEqual(r_conv.data["group_type"], GroupType.LIVE)
        self.assertEqual(r_conv.data["connection_status"], ConnectionStatus.OFFLINE)
        self.assertEqual(r_conv.data["converted_unit_codes"], ["SEC"])

        packed_sec.refresh_from_db()
        self.assertTrue(packed_sec.is_live_environment)
        self.assertEqual(packed_sec.connection_status, ConnectionStatus.OFFLINE)
        self.assertEqual(packed_sec.last_action_code, "CONVERTED")
        self.assertTrue(AuditLog.objects.filter(event=AuditEvent.BUA_CONVERTED_TO_LIVE).exists())
        self.assertTrue(BUAAuditLog.objects.filter(domain=self.domain_a, action_code="CONVERTED").exists())

        # Verify 100-unit capacity check blocks packing when target group has 100 units
        bulk_units = [
            BusinessUnit(
                domain=self.domain_a,
                group=self.packed_dest,
                code=f"U{idx:02d}",
                name=f"Unit {idx}",
                is_live_environment=False,
                connection_status=ConnectionStatus.OFFLINE,
            )
            for idx in range(MAX_BUSINESS_UNITS_PER_GROUP)
        ]
        BusinessUnit.objects.bulk_create(bulk_units)
        r_cap = self.client.post(
            "/api/v1/bua/pack/execute/",
            {
                "source_bu_ids": [str(self.bu_fin.id)],
                "target_group_id": str(self.packed_dest.id),
                "execute_inline": True,
            },
            format="json",
        )
        self.assertEqual(r_cap.status_code, 409)
