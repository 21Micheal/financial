"""
bua/tests_stage6.py

Automated integration tests for Phase 6 Extension — Stage 6:
  - Controlled Business Unit Deletion preflight assessment
  - Blocking posted transactions, Online status, active sessions, exclusive locks, active archived traces,
    completed archive relationships, and registered future-module blocking adapters
  - Mandatory backup reference & two-step confirmation code validation
  - Atomic deletion + module cleanup execution + permanent durable `BUAAuditLog` / `BUAOperationJob` /
    `AuditLog` retention surviving BU deletion + safe operator default detachment + cross-tenant `403`
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role
from audit.models import AuditEvent, AuditLog
from bua.models import (
    AccountReference,
    AddressRecord,
    ArchiveDesignation,
    ArchiveJob,
    ArchivedRecordTrace,
    BUAAuditLog,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    BusinessUnitOperationLock,
    ConnectionStatus,
    GroupType,
    OperationJobStatus,
    OperationJobType,
    OperationLockType,
    OperatorPreference,
    OperatorSession,
    SessionScope,
    AddressDesignation,
)
from bua.services import get_or_create_bu_config, get_or_create_domain_for_organization
from bua.services_delete import (
    DeletionDependencyAdapter,
    register_deletion_adapter,
    reset_default_deletion_adapters,
)
from licensing.models import ClientOrganization

User = get_user_model()


class _BlockingReportModelAdapter(DeletionDependencyAdapter):
    module_key = "REPORT_MODELS"
    module_label = "Report Models (Test Adapter)"

    def is_implemented(self) -> bool:
        return True

    def assess(self, bu: BusinessUnit) -> dict:
        if bu.code == "BLK":
            return {
                "module_key": self.module_key,
                "module_label": self.module_label,
                "implemented": True,
                "blocking": True,
                "count": 2,
                "detail": "2 active Report Models must be removed before deletion.",
            }
        return {
            "module_key": self.module_key,
            "module_label": self.module_label,
            "implemented": True,
            "blocking": False,
            "count": 0,
            "detail": "No active Report Models.",
        }

    def cleanup_for_unit(self, bu: BusinessUnit, *, actor) -> dict:
        return {"module_key": self.module_key, "cleaned": 1}


class BUAStage6DeletionTests(TestCase):
    def setUp(self):
        reset_default_deletion_adapters()
        self.client = APIClient()
        self.org_a = ClientOrganization.objects.create(name="Delete Org A", code="DELA")
        self.org_b = ClientOrganization.objects.create(name="Delete Org B", code="DELB")
        self.domain_a = get_or_create_domain_for_organization(self.org_a)
        self.domain_b = get_or_create_domain_for_organization(self.org_b)

        self.admin_a = User.objects.create_user(
            email="del_admin_a@example.com",
            password="Password123!",
            role=Role.ADMIN,
            organization=self.org_a,
        )
        self.admin_b = User.objects.create_user(
            email="del_admin_b@example.com",
            password="Password123!",
            role=Role.ADMIN,
            organization=self.org_b,
        )
        self.finance_a = User.objects.create_user(
            email="del_fin_a@example.com",
            password="Password123!",
            role=Role.FINANCIAL_USER,
            organization=self.org_a,
        )

        self.live_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="LIVE-DEL",
            name="Live Group",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.store_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="ST-DEL",
            name="Store Group",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )

        self.bu_posted = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="PST",
            name="Posted Transactions BU",
            connection_status=ConnectionStatus.OFFLINE,
            has_posted_transactions=True,
        )
        self.bu_clean = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="CLN",
            name="Clean Removable BU",
            connection_status=ConnectionStatus.ONLINE,  # Starts Online so status check tested
            has_posted_transactions=False,
        )
        self.bu_child = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.store_grp,
            code="CHD",
            name="Copied Store Unit",
            is_live_environment=False,
            connection_status=ConnectionStatus.OFFLINE,
            copied_from=self.bu_clean,
            sync_required=True,
        )
        AccountReference.objects.create(
            domain=self.domain_a,
            business_unit=self.bu_clean,
            account_code="70010",
            name="BU Rounding Account",
        )
        addr = AddressRecord.objects.create(
            domain=self.domain_a,
            address_code="0000000000",
            description="HQ",
        )
        BusinessUnitNameConfig.objects.create(
            domain=self.domain_a,
            business_unit=self.bu_clean,
            short_heading="Clean BU",
            invoice_address=addr,
        )
        BusinessUnitAddressLink.objects.create(
            business_unit=self.bu_clean,
            address=addr,
            designation=AddressDesignation.PRIMARY,
        )
        OperatorPreference.objects.create(user=self.admin_a, default_business_unit=self.bu_clean)

    def tearDown(self):
        reset_default_deletion_adapters()

    def test_deletion_safeguards_block_posted_online_sessions_locks_archived_and_cross_tenant(self):
        # Non-admin & cross-tenant blocked
        self.client.force_authenticate(user=self.finance_a)
        self.assertEqual(
            self.client.get(f"/api/v1/bua/business-units/{self.bu_clean.id}/delete/assess/").status_code,
            403,
        )
        self.client.force_authenticate(user=self.admin_b)
        self.assertEqual(
            self.client.get(f"/api/v1/bua/business-units/{self.bu_clean.id}/delete/assess/").status_code,
            403,
        )

        self.client.force_authenticate(user=self.admin_a)

        # Posted transactions block deletion
        r_pst = self.client.get(f"/api/v1/bua/business-units/{self.bu_posted.id}/delete/assess/")
        self.assertEqual(r_pst.status_code, 200)
        self.assertFalse(r_pst.data["can_delete"])
        self.assertTrue(any(b["key"] == "posted_transactions" for b in r_pst.data["blockers"]))

        # Online + active session + active lock block deletion on bu_clean
        sess = OperatorSession.objects.create(
            user=self.admin_a,
            domain=self.domain_a,
            business_unit=self.bu_clean,
            session_scope=SessionScope.BUSINESS_UNIT,
            session_key="del-sess-1",
        )
        lock = BusinessUnitOperationLock.objects.create(
            domain=self.domain_a,
            business_unit=self.bu_clean,
            operation_type=OperationLockType.BACKUP,
            locked_by=self.admin_a,
            expires_at=timezone.now() + timezone.timedelta(minutes=10),
        )
        r_cln_blk = self.client.get(f"/api/v1/bua/business-units/{self.bu_clean.id}/delete/assess/")
        self.assertFalse(r_cln_blk.data["can_delete"])
        blocker_keys = {b["key"] for b in r_cln_blk.data["blockers"]}
        self.assertIn("status_not_offline", blocker_keys)
        self.assertIn("active_sessions", blocker_keys)
        self.assertIn("active_locks", blocker_keys)

        # Attempting confirm while blocked -> 409
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/business-units/{self.bu_clean.id}/delete/confirm/",
                {
                    "confirm_code": "CLN",
                    "confirm_acknowledge": True,
                    "backup_confirmed": True,
                    "backup_reference": "BK-001",
                },
                format="json",
            ).status_code,
            409,
        )

        # Clear session & lock, take Offline, test future-module blocking adapter hook
        sess.delete()
        lock.delete()
        self.bu_clean.connection_status = ConnectionStatus.OFFLINE
        self.bu_clean.save(update_fields=["connection_status"])

        bu_blk = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="BLK",
            name="Report Blocked BU",
            connection_status=ConnectionStatus.OFFLINE,
        )
        register_deletion_adapter(_BlockingReportModelAdapter())
        r_mod_blk = self.client.get(f"/api/v1/bua/business-units/{bu_blk.id}/delete/assess/")
        self.assertFalse(r_mod_blk.data["can_delete"])
        self.assertTrue(any(b["key"] == "module_report_models" for b in r_mod_blk.data["blockers"]))

        # Active ArchivedRecordTrace blocks deletion
        op = BUAOperationJob.objects.create(
            operation_type=OperationJobType.ARCHIVE,
            organization=self.org_a,
            domain=self.domain_a,
            business_unit=self.bu_clean,
            status=OperationJobStatus.COMPLETED,
        )
        ajob = ArchiveJob.objects.create(
            operation_job=op,
            organization=self.org_a,
            domain=self.domain_a,
            live_bu=self.bu_clean,
            archive_bu=self.bu_posted,
            live_bu_code="CLN",
            archive_bu_code="PST",
            archive_code="ARC-TEST-1",
        )
        ArchivedRecordTrace.objects.create(
            archive_job=ajob,
            domain=self.domain_a,
            source_bu=self.bu_clean,
            archive_bu=self.bu_posted,
            source_bu_code="CLN",
            archive_bu_code="PST",
            module_key="ORDER_FULFILMENT",
            category_key="sales_order",
            original_record_id="SO-1",
        )
        r_tr = self.client.get(f"/api/v1/bua/business-units/{self.bu_clean.id}/delete/assess/")
        self.assertFalse(r_tr.data["can_delete"])
        self.assertTrue(any(b["key"] == "archived_transactions" for b in r_tr.data["blockers"]))

    def test_controlled_deletion_succeeds_and_retains_durable_history(self):
        register_deletion_adapter(_BlockingReportModelAdapter())
        self.client.force_authenticate(user=self.admin_a)

        self.bu_clean.connection_status = ConnectionStatus.OFFLINE
        self.bu_clean.save(update_fields=["connection_status"])

        r_ok = self.client.get(f"/api/v1/bua/business-units/{self.bu_clean.id}/delete/assess/")
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.data["can_delete"])
        self.assertEqual(r_ok.data["internal_dependencies"]["user_defaults"], 1)
        self.assertEqual(r_ok.data["internal_dependencies"]["child_copies"], 1)

        # Missing backup_reference or mismatched confirm_code rejected (400)
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/business-units/{self.bu_clean.id}/delete/confirm/",
                {
                    "confirm_code": "CLN",
                    "confirm_acknowledge": True,
                    "backup_confirmed": False,
                    "backup_reference": "",
                },
                format="json",
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/business-units/{self.bu_clean.id}/delete/confirm/",
                {
                    "confirm_code": "WRONG",
                    "confirm_acknowledge": True,
                    "backup_confirmed": True,
                    "backup_reference": "BK-20261222-CLN",
                },
                format="json",
            ).status_code,
            400,
        )

        # Execute controlled deletion
        deleted_id = str(self.bu_clean.id)
        r_del = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_clean.id}/delete/confirm/",
            {
                "confirm_code": "CLN",
                "confirm_acknowledge": True,
                "backup_confirmed": True,
                "backup_reference": "BK-20261222-CLN",
                "comment": "Decommissioned test subsidiary",
            },
            format="json",
        )
        self.assertEqual(r_del.status_code, 200, r_del.data)
        self.assertTrue(r_del.data["deleted"])
        self.assertEqual(r_del.data["deleted_bu_code"], "CLN")

        # BU row removed, default preference cleared, child unit survived with copied_from=None
        self.assertFalse(BusinessUnit.objects.filter(id=deleted_id).exists())
        pref = OperatorPreference.objects.get(user=self.admin_a)
        self.assertIsNone(pref.default_business_unit_id)
        self.bu_child.refresh_from_db()
        self.assertIsNone(self.bu_child.copied_from_id)

        # Durable BUA History, OperationJob, and central AuditLog survived deletion!
        self.assertTrue(
            BUAAuditLog.objects.filter(
                domain=self.domain_a,
                action_code="DELETE_BU",
                entity_code="CLN",
                group_code_snapshot="LIVE-DEL",
            ).exists()
        )
        self.assertTrue(
            BUAOperationJob.objects.filter(
                id=r_del.data["job_id"],
                operation_type=OperationJobType.DELETE_BU,
                entity_code_snapshot="CLN",
            ).exists()
        )
        self.assertTrue(AuditLog.objects.filter(event=AuditEvent.BUA_UNIT_DELETED).exists())
