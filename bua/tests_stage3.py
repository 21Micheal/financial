"""
bua/tests_stage3.py

Automated integration tests for Phase 6 Extension — Stage 3:
  - Business Unit Synchronization Engine & Extensible `SyncObjectAdapter` Registry
  - Domain vs Packed Store snapshot analysis, 9 sync statuses & 10 calculated summary columns
  - Resolution options (`USE_TARGET`, `USE_SOURCE`, `CREATE_NEW`, `CREATE_IN_TARGET`, `MAP_TO_EXISTING`, `IGNORE`)
  - Validation rules (mandatory IGNORE block, CREATE_IN_TARGET duplicate block, CREATE_NEW collision detection,
    Document Format BU ownership validation)
  - Bulk resolution filters + dry-run preview + apply
  - Parent-child reference remapping, atomic rollback on error, idempotent replay, Group partial vs complete sync,
    tenant isolation & audit logging
"""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role
from audit.models import AuditEvent, AuditLog
from bua.models import (
    AddressDesignation,
    AddressRecord,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    ConnectionStatus,
    CurrencyCode,
    CurrencyPeriodRate,
    DataAccessGroup,
    FinancialCalendar,
    GroupType,
    PaymentTermsGroup,
    SyncConflictItem,
    SyncJob,
    SyncObjectResult,
    SyncResolutionChoice,
    SyncStatus,
)
from bua.services import get_or_create_bu_config, get_or_create_domain_for_organization
from bua.services_sync import execute_sync_job
from licensing.models import ClientOrganization

User = get_user_model()


class BUAStage3SynchronizationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.org_a = ClientOrganization.objects.create(name="Sync Org A", code="SYNA")
        self.org_b = ClientOrganization.objects.create(name="Sync Org B", code="SYNB")
        self.domain_a = get_or_create_domain_for_organization(self.org_a)
        self.domain_b = get_or_create_domain_for_organization(self.org_b)

        self.admin_a = User.objects.create_user(
            email="syncadmin_a@example.com",
            password="Password123!",
            role=Role.ADMIN,
            organization=self.org_a,
        )
        self.admin_b = User.objects.create_user(
            email="syncadmin_b@example.com",
            password="Password123!",
            role=Role.ADMIN,
            organization=self.org_b,
        )
        self.finance_a = User.objects.create_user(
            email="syncfin_a@example.com",
            password="Password123!",
            role=Role.FINANCIAL_USER,
            organization=self.org_a,
        )

        # Target Domain Reference Data
        CurrencyCode.objects.create(domain=self.domain_a, code="USD", name="US Dollar", decimal_places=2)
        CurrencyCode.objects.create(domain=self.domain_a, code="EUR", name="Euro", decimal_places=2)
        CurrencyPeriodRate.objects.create(
            domain=self.domain_a,
            from_currency="USD",
            to_currency="EUR",
            fiscal_year=2026,
            period_number=1,
            rate=Decimal("0.92000000"),
        )
        self.cal_a = FinancialCalendar.objects.create(
            domain=self.domain_a, code="CAL1", name="Standard 12", fiscal_year=2026, period_count=12
        )
        self.dag_old = DataAccessGroup.objects.create(domain=self.domain_a, code="DAG1", name="Original DAG")
        self.ptg_opt = PaymentTermsGroup.objects.create(domain=self.domain_a, code="NET30", name="Net 30")
        self.addr_old = AddressRecord.objects.create(domain=self.domain_a, address_code="ADDR01", description="Old Street")
        self.addr_existing = AddressRecord.objects.create(
            domain=self.domain_a, address_code="0000000000", description="HQ Standard Address"
        )

        self.store_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="ST-SYNC",
            name="Sync Store Group",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
            sync_required=True,
        )
        self.packed_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="PK-SYNC",
            name="Packed Snapshot Group",
            group_type=GroupType.PACKED_STORE,
            connection_status=ConnectionStatus.OFFLINE,
            sync_required=True,
            domain_snapshot={
                "currency_codes": [{"code": "USD", "name": "Packed Dollar", "decimal_places": 2, "is_active": True}]
            },
        )

        # Store BU with rich master-data drift (missing JPY, drifted USD & CAL1, drifted DAG1, optional NET30, wrong DOC FMT BU)
        self.bu_syn = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.store_grp,
            code="SYN",
            name="Sync Target Unit",
            is_live_environment=False,
            connection_status=ConnectionStatus.OFFLINE,
            sync_required=True,
            sync_reason="Restored backup requires sync",
            data_access_group=self.dag_old,
            copy_metadata={
                "source_snapshot": {
                    "currency_codes": [
                        {"code": "USD", "name": "US Dollar Legacy", "decimal_places": 3, "is_active": True},
                        {"code": "JPY", "name": "Japanese Yen", "decimal_places": 0, "is_active": True},
                    ],
                    "financial_calendars": [
                        {"code": "CAL1", "name": "13-Period Fiscal", "fiscal_year": 2026, "period_count": 13, "is_active": True},
                    ],
                    "data_access_groups": [
                        {"code": "DAG1", "name": "Legacy DAG Name", "description": "Old", "is_active": True},
                    ],
                    "payment_terms_groups": [
                        {"code": "NET30", "name": "Legacy Net 30", "description": "Opt", "is_active": True},
                    ],
                    "addresses": [
                        {"code": "ADDR01", "description": "Old Street (Packed)", "city": "Nairobi", "country": "KE", "email": "", "is_active": True},
                    ],
                },
                "document_formats": [
                    {"code": "INV01", "name": "Invoice Format", "target_bu_code": "OLD"},
                ],
            },
        )
        cfg = get_or_create_bu_config(self.bu_syn)
        # Simulate a restored BU referencing JPY before JPY exists in Target Domain
        type(cfg).objects.filter(pk=cfg.pk).update(v1_currency_code="JPY", financial_calendar=self.cal_a)
        BusinessUnitNameConfig.objects.create(
            domain=self.domain_a,
            business_unit=self.bu_syn,
            short_heading="Sync Target Unit",
            payment_terms_group=self.ptg_opt,
            invoice_address=self.addr_old,
        )
        BusinessUnitAddressLink.objects.create(
            business_unit=self.bu_syn,
            address=self.addr_old,
            designation=AddressDesignation.REGISTERED,
        )

        self.bu_clean = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.store_grp,
            code="CLN",
            name="Clean Peer Unit",
            is_live_environment=False,
            connection_status=ConnectionStatus.OFFLINE,
            sync_required=True,
        )
        cfg_clean = get_or_create_bu_config(self.bu_clean)
        cfg_clean.v1_currency_code = "USD"
        cfg_clean.save()

    def test_permissions_and_cross_tenant_blocked(self):
        self.client.force_authenticate(user=self.finance_a)
        r_fin = self.client.post(
            "/api/v1/bua/sync/analyze/",
            {"entity_type": "BUSINESS_UNIT", "entity_id": str(self.bu_syn.id)},
            format="json",
        )
        self.assertEqual(r_fin.status_code, 403)

        self.client.force_authenticate(user=self.admin_b)
        r_cross = self.client.post(
            "/api/v1/bua/sync/analyze/",
            {"entity_type": "BUSINESS_UNIT", "entity_id": str(self.bu_syn.id)},
            format="json",
        )
        self.assertEqual(r_cross.status_code, 403)

    def test_analyze_validate_conflict_rules_remapping_and_atomic_execution(self):
        self.client.force_authenticate(user=self.admin_a)

        # 1. Analyze BU Synchronization
        r_an = self.client.post(
            "/api/v1/bua/sync/analyze/",
            {"entity_type": "BUSINESS_UNIT", "entity_id": str(self.bu_syn.id), "comment": "Initial check"},
            format="json",
        )
        self.assertEqual(r_an.status_code, 201, r_an.data)
        job_id = r_an.data["id"]
        self.assertEqual(r_an.data["sync_status"], SyncStatus.READY_FOR_VALIDATION)
        self.assertGreater(r_an.data["unresolved_count"], 0)

        # Verify backend calculated summary counts exist with all 10 fields
        cur_sum = next(s for s in r_an.data["object_summaries"] if s["object_type"] == "CURRENCY_CODE")
        self.assertEqual(cur_sum["total"], 2)
        self.assertEqual(cur_sum["unresolved"], 2)

        # Check conflict list + field diffs + children preview on USD
        r_conf = self.client.get(f"/api/v1/bua/sync/jobs/{job_id}/conflicts/")
        self.assertEqual(r_conf.status_code, 200)
        items_by_key = {(c["object_type"], c["record_code"]): c for c in r_conf.data["items"]}

        usd_item = items_by_key[("CURRENCY_CODE", "USD")]
        self.assertTrue(any(d["field"] == "decimal_places" for d in usd_item["diff_fields"]))
        self.assertTrue(any(ch["type"] == "CurrencyPeriodRate" for ch in usd_item["children_preview"]))

        jpy_item = items_by_key[("CURRENCY_CODE", "JPY")]
        self.assertFalse(jpy_item["exists_in_target"])
        self.assertTrue(jpy_item["is_mandatory"])

        cal_item = items_by_key[("FINANCIAL_CALENDAR", "CAL1")]
        dag_item = items_by_key[("DATA_ACCESS_GROUP", "DAG1")]
        ptg_item = items_by_key[("PAYMENT_TERMS_GROUP", "NET30")]
        addr_item = items_by_key[("ADDRESS_RECORD", "ADDR01")]
        doc_item = items_by_key[("DOCUMENT_FORMAT", "INV01")]

        # 2. Enforce validation blocks
        # Cannot IGNORE mandatory JPY
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{jpy_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.IGNORE},
                format="json",
            ).status_code,
            400,
        )
        # Cannot CREATE_IN_TARGET existing USD
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{usd_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.CREATE_IN_TARGET},
                format="json",
            ).status_code,
            400,
        )
        # Cannot USE_TARGET on DOCUMENT_FORMAT targeting OLD instead of SYN
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{doc_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.USE_TARGET},
                format="json",
            ).status_code,
            400,
        )
        # Cannot CREATE_NEW colliding with existing DAG1
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{dag_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.CREATE_NEW, "new_target_code": "DAG1"},
                format="json",
            ).status_code,
            400,
        )

        # Execute blocked (409) while unresolved items remain
        self.assertEqual(
            self.client.post(f"/api/v1/bua/sync/jobs/{job_id}/execute/", {}, format="json").status_code,
            409,
        )

        # 3. Apply valid resolutions across all 6 strategies
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{jpy_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.CREATE_IN_TARGET},
                format="json",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{usd_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.USE_SOURCE},
                format="json",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{cal_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.USE_TARGET},
                format="json",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{dag_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.CREATE_NEW, "new_target_code": "DAG2"},
                format="json",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{addr_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.MAP_TO_EXISTING, "mapped_target_code": "0000000000"},
                format="json",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/sync/jobs/{job_id}/conflicts/{doc_item['id']}/resolve/",
                {"resolution": SyncResolutionChoice.USE_SOURCE},
                format="json",
            ).status_code,
            200,
        )

        # Bulk preview + apply IGNORE on optional NET30
        r_bprev = self.client.post(
            f"/api/v1/bua/sync/jobs/{job_id}/conflicts/bulk-resolve/",
            {
                "filters": {"is_mandatory": "false", "resolution": "UNRESOLVED"},
                "resolution": SyncResolutionChoice.IGNORE,
                "dry_run": True,
            },
            format="json",
        )
        self.assertEqual(r_bprev.status_code, 200)
        self.assertEqual(r_bprev.data["eligible_count"], 1)
        self.assertEqual(r_bprev.data["items"][0]["id"], ptg_item["id"])

        r_bapp = self.client.post(
            f"/api/v1/bua/sync/jobs/{job_id}/conflicts/bulk-resolve/",
            {
                "filters": {"is_mandatory": "false", "resolution": "UNRESOLVED"},
                "resolution": SyncResolutionChoice.IGNORE,
                "dry_run": False,
            },
            format="json",
        )
        self.assertEqual(r_bapp.status_code, 200)

        # 4. Validate -> READY_FOR_SYNCHRONIZATION & can_execute=True
        r_val = self.client.post(f"/api/v1/bua/sync/jobs/{job_id}/validate/", {}, format="json")
        self.assertEqual(r_val.status_code, 200)
        self.assertEqual(r_val.data["sync_status"], SyncStatus.READY_FOR_SYNCHRONIZATION)
        self.assertTrue(r_val.data["can_execute"])

        # Final preview does not mutate records yet
        r_prev = self.client.post(
            f"/api/v1/bua/sync/jobs/{job_id}/execute/",
            {"preview_only": True},
            format="json",
        )
        self.assertEqual(r_prev.status_code, 200)
        self.assertFalse(CurrencyCode.objects.filter(domain=self.domain_a, code="JPY").exists())

        # 5. Execute synchronization atomically
        r_exec = self.client.post(
            f"/api/v1/bua/sync/jobs/{job_id}/execute/",
            {"preview_only": False, "comment": "Full reconciliation execute"},
            format="json",
        )
        self.assertEqual(r_exec.status_code, 200, r_exec.data)
        self.assertEqual(r_exec.data["sync_status"], SyncStatus.COMPLETED)
        self.assertFalse(r_exec.data["idempotent_replay"])

        # Verify effects in DB:
        # - JPY created in Domain
        self.assertTrue(CurrencyCode.objects.filter(domain=self.domain_a, code="JPY").exists())
        # - USD retained Target values (USE_SOURCE)
        usd = CurrencyCode.objects.get(domain=self.domain_a, code="USD")
        self.assertEqual(usd.name, "US Dollar")
        self.assertEqual(usd.decimal_places, 2)
        # - CAL1 overwritten with Source (USE_TARGET)
        self.cal_a.refresh_from_db()
        self.assertEqual(self.cal_a.period_count, 13)
        # - DAG2 created & BU remapped cleanly
        self.bu_syn.refresh_from_db()
        self.assertEqual(self.bu_syn.data_access_group.code, "DAG2")
        # - Address children (AddressLink + BUN invoice_address) remapped to 0000000000
        self.assertEqual(
            BusinessUnitAddressLink.objects.get(business_unit=self.bu_syn).address.address_code,
            "0000000000",
        )
        self.assertEqual(
            BusinessUnitNameConfig.objects.get(business_unit=self.bu_syn).invoice_address.address_code,
            "0000000000",
        )
        # - Document format aligned to SYN
        self.assertEqual(self.bu_syn.copy_metadata["document_formats"][0]["target_bu_code"], "SYN")
        # - sync_required cleared on bu_syn, BUT store_grp still sync_required=True because bu_clean wasn't synced yet!
        self.assertFalse(self.bu_syn.sync_required)
        self.store_grp.refresh_from_db()
        self.assertTrue(self.store_grp.sync_required)

        # Idempotent replay returns same report cleanly
        r_rep = self.client.post(f"/api/v1/bua/sync/jobs/{job_id}/execute/", {}, format="json")
        self.assertEqual(r_rep.status_code, 200)
        self.assertTrue(r_rep.data["idempotent_replay"])

        # Audit logs recorded
        self.assertTrue(BUAAuditLog.objects.filter(domain=self.domain_a, action_code="SYNCHRONIZE").exists())
        self.assertTrue(AuditLog.objects.filter(event=AuditEvent.BUA_SYNCHRONIZED).exists())

    def test_group_batch_sync_packed_store_and_rollback_on_failure(self):
        self.client.force_authenticate(user=self.admin_a)

        # Packed Store analysis picks up PACKED_SNAPSHOT mode automatically
        bu_packed = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.packed_grp,
            code="PKD",
            name="Packed BU",
            is_live_environment=False,
            connection_status=ConnectionStatus.OFFLINE,
            sync_required=True,
        )
        r_pk = self.client.post(
            "/api/v1/bua/sync/analyze/",
            {"entity_type": "BUSINESS_UNIT", "entity_id": str(bu_packed.id)},
            format="json",
        )
        self.assertEqual(r_pk.status_code, 201)
        self.assertEqual(r_pk.data["target_mode"], "PACKED_SNAPSHOT")
        self.assertEqual(r_pk.data["unresolved_count"], 1)  # Packed Dollar vs US Dollar

        # Group batch sync on store_grp where bu_syn is already in sync and bu_clean needs sync -> clears group!
        self.bu_syn.sync_required = False
        self.bu_syn.copy_metadata = {}
        self.bu_syn.save(update_fields=["sync_required", "copy_metadata"])
        cfg = get_or_create_bu_config(self.bu_syn)
        cfg.v1_currency_code = "USD"
        cfg.save()

        r_grp = self.client.post(
            "/api/v1/bua/sync/analyze/",
            {"entity_type": "GROUP", "entity_id": str(self.store_grp.id)},
            format="json",
        )
        self.assertEqual(r_grp.status_code, 201)
        grp_job_id = r_grp.data["id"]
        self.assertTrue(r_grp.data["is_group_batch"])
        self.assertEqual(len(r_grp.data["unit_results"]), 2)
        self.assertEqual(r_grp.data["unresolved_count"], 0)
        self.client.post(f"/api/v1/bua/sync/jobs/{grp_job_id}/validate/", {}, format="json")
        r_exec = self.client.post(f"/api/v1/bua/sync/jobs/{grp_job_id}/execute/", {}, format="json")
        self.assertEqual(r_exec.status_code, 200)
        self.store_grp.refresh_from_db()
        self.assertFalse(self.store_grp.sync_required)

        # Test rollback safety on unexpected mid-sync failure
        job_pk = SyncJob.objects.get(id=r_pk.data["id"])
        conflict_pk = SyncConflictItem.objects.get(sync_job=job_pk)
        self.client.post(
            f"/api/v1/bua/sync/jobs/{job_pk.id}/conflicts/{conflict_pk.id}/resolve/",
            {"resolution": SyncResolutionChoice.USE_TARGET},
            format="json",
        )
        with patch("bua.services_sync.CurrencyCodeSyncAdapter.apply_item", side_effect=RuntimeError("Simulated DB crash")):
            r_fail = self.client.post(f"/api/v1/bua/sync/jobs/{job_pk.id}/execute/", {}, format="json")
            self.assertEqual(r_fail.status_code, 400)
        job_pk.refresh_from_db()
        bu_packed.refresh_from_db()
        self.assertEqual(job_pk.sync_status, SyncStatus.FAILED_SYNCHRONIZATION)
        self.assertTrue(bu_packed.sync_required)
        self.assertEqual(CurrencyCode.objects.get(domain=self.domain_a, code="USD").name, "US Dollar")
