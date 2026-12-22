"""
bua/tests_stage7.py

Automated integration tests for Phase 6 Extension — Stage 7:
  1. Referential Integrity Check & View Errors (IntegrityIssue + Sync flagging + Adapters)
  2. Enable Trusted Constraints (Inspect + Validate)
  3. Clear Work Tables (Retention policy save, Dry-run preview, Safe cleanup & Pending module indicators)
  4. Housekeeping (Stale sessions + draining transitions + expired locks)
  5. Base Language Management (Amend Base Language & Update Base Language Descriptions preserving custom entries)
  6. Recreate Missing Foreign Keys (Domain/BU allowed; Group explicitly blocked)
  7. Role & Cross-Tenant Isolation Enforcement
"""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from licensing.models import ClientOrganization

from .models import (
    AccountReference,
    BUAAuditLog,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitGroup,
    BusinessUnitOperationLock,
    ConnectionStatus,
    CurrencyCode,
    Domain,
    GroupType,
    IntegrityIssue,
    IntegrityIssueSeverity,
    LocalizationObjectType,
    LocalizationText,
    OperationJobType,
    OperationLockType,
    OperatorSession,
    SessionScope,
    SyncJob,
    SyncStatus,
)
from .services import get_or_create_bu_config, get_or_create_domain_for_organization
from .services_advanced import (
    IntegrityCheckAdapter,
    register_integrity_adapter,
    reset_default_integrity_adapters,
)

User = get_user_model()


class BUAStage7AdvancedTests(TestCase):
    def setUp(self):
        self.org1 = ClientOrganization.objects.create(code="ORG7A", name="Org Seven A")
        self.org2 = ClientOrganization.objects.create(code="ORG7B", name="Org Seven B")

        self.domain1 = get_or_create_domain_for_organization(self.org1)
        self.domain2 = get_or_create_domain_for_organization(self.org2)

        self.admin1 = User.objects.create_user(
            email="admin7a@example.com",
            password="Password123!",
            role="admin",
            organization=self.org1,
        )
        self.admin2 = User.objects.create_user(
            email="admin7b@example.com",
            password="Password123!",
            role="admin",
            organization=self.org2,
        )
        self.finance1 = User.objects.create_user(
            email="fin7a@example.com",
            password="Password123!",
            role="financial_user",
            organization=self.org1,
        )

        self.grp_live = BusinessUnitGroup.objects.create(
            domain=self.domain1,
            code="LIVE7",
            name="Live Group 7",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        CurrencyCode.objects.create(domain=self.domain1, code="USD", name="US Dollar", decimal_places=2)
        AccountReference.objects.create(domain=self.domain1, account_code="4000", name="Rounding Account", is_memo=False)

        self.bu1 = BusinessUnit.objects.create(
            domain=self.domain1,
            group=self.grp_live,
            code="BUA",
            name="Clean Business Unit",
            connection_status=ConnectionStatus.OFFLINE,
        )
        cfg = get_or_create_bu_config(self.bu1)
        cfg.v1_currency_code = "USD"
        cfg.save()

        self.client = APIClient()

    def tearDown(self):
        reset_default_integrity_adapters()

    def test_referential_integrity_detects_broken_references_custom_adapter_and_issues_endpoint(self):
        # Introduce a broken currency code and a memo balancing account directly at DB level
        bad_bu = BusinessUnit.objects.create(
            domain=self.domain1,
            group=self.grp_live,
            code="BAD",
            name="Broken Ref BU",
            connection_status=ConnectionStatus.OFFLINE,
        )
        bad_cfg = get_or_create_bu_config(bad_bu)
        type(bad_cfg).objects.filter(pk=bad_cfg.pk).update(
            v1_currency_code="ZZQ",
            v2_credit_account_code="MEM9",
        )
        AccountReference.objects.create(
            domain=self.domain1,
            account_code="MEM9",
            name="Memo Stats Account",
            is_memo=True,
        )

        class _DummyModuleIntegrityAdapter(IntegrityCheckAdapter):
            module_key = "DUMMY_GL"
            module_label = "Dummy GL"

            def is_implemented(self):
                return True

            def scan(self, *, domain, scope_type, group, business_unit):
                return [
                    {
                        "entity_type": "BUSINESS_UNIT",
                        "entity_code": "BAD",
                        "table_or_object": "gl_journal",
                        "record_identifier": "JRN-100",
                        "expected_relationship": "Account active in Domain",
                        "actual_relationship": "Orphan GL account",
                        "description": "Orphan account detected by custom module adapter.",
                        "severity": IntegrityIssueSeverity.WARNING,
                        "recommended_correction": "Map missing GL account.",
                    }
                ]

        register_integrity_adapter(_DummyModuleIntegrityAdapter())

        self.client.force_authenticate(user=self.admin1)
        resp = self.client.post(
            "/api/v1/bua/advanced/referential-integrity/",
            {
                "scope_type": "BUSINESS_UNIT",
                "business_unit_id": str(bad_bu.id),
                "auto_flag_sync": True,
                "comment": "Stage 7 integrity scan",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "COMPLETED_WITH_ERRORS")
        self.assertGreaterEqual(data["error_count"], 2)
        self.assertGreaterEqual(data["warning_count"], 1)
        self.assertIn("BAD", data["flagged_sync_units"])

        bad_bu.refresh_from_db()
        self.assertTrue(bad_bu.sync_required)

        issues_resp = self.client.get(f"/api/v1/bua/jobs/{data['job_id']}/integrity-issues/")
        self.assertEqual(issues_resp.status_code, 200)
        issues = issues_resp.json()["issues"]
        self.assertTrue(any("ZZQ" in i["description"] for i in issues))
        self.assertTrue(any("Memo" in i["description"] for i in issues))
        self.assertTrue(any("gl_journal" == i["table_or_object"] for i in issues))

        # Clean unit passes cleanly
        clean_resp = self.client.post(
            "/api/v1/bua/advanced/referential-integrity/",
            {"scope_type": "BUSINESS_UNIT", "business_unit_id": str(self.bu1.id)},
            format="json",
        )
        self.assertEqual(clean_resp.status_code, 200)
        self.assertEqual(clean_resp.json()["error_count"], 0)
        self.assertEqual(clean_resp.json()["status"], "COMPLETED")

    def test_trusted_constraints_inspection_and_validation(self):
        self.client.force_authenticate(user=self.admin1)
        inspect_resp = self.client.get("/api/v1/bua/advanced/trusted-constraints/")
        self.assertEqual(inspect_resp.status_code, 200)
        self.assertGreater(inspect_resp.json()["total_constraints"], 0)

        run_resp = self.client.post(
            "/api/v1/bua/advanced/trusted-constraints/",
            {"comment": "Validate BUA trusted constraints"},
            format="json",
        )
        self.assertEqual(run_resp.status_code, 200)
        self.assertEqual(run_resp.json()["status"], "COMPLETED")
        self.assertTrue(
            BUAOperationJob.objects.filter(domain=self.domain1, operation_type=OperationJobType.ENABLE_CONSTRAINTS).exists()
        )

    def test_clear_work_tables_dry_run_policy_and_safe_execution(self):
        old_time = timezone.now() - timedelta(days=15)

        # Create 1 stale inactive session (>15d), 1 active session (must be kept),
        # 1 old released lock, and 1 failed SyncJob staging record
        stale_sess = OperatorSession.objects.create(
            user=self.admin1,
            domain=self.domain1,
            business_unit=self.bu1,
            session_scope=SessionScope.BUSINESS_UNIT,
            is_active=False,
        )
        OperatorSession.objects.filter(pk=stale_sess.pk).update(last_heartbeat_at=old_time)

        active_sess = OperatorSession.objects.create(
            user=self.finance1,
            domain=self.domain1,
            business_unit=self.bu1,
            session_scope=SessionScope.BUSINESS_UNIT,
            is_active=True,
        )

        old_lock = BusinessUnitOperationLock.objects.create(
            domain=self.domain1,
            business_unit=self.bu1,
            operation_type=OperationLockType.COPY,
            locked_by=self.admin1,
            expires_at=old_time,
            is_active=False,
        )
        completed_job = BUAOperationJob.objects.create(
            operation_type=OperationJobType.SYNC,
            organization=self.org1,
            domain=self.domain1,
            business_unit=self.bu1,
        )
        sync_job = SyncJob.objects.create(
            operation_job=completed_job,
            domain=self.domain1,
            source_bu=self.bu1,
            sync_status=SyncStatus.FAILED_VALIDATION,
        )
        SyncJob.objects.filter(pk=sync_job.pk).update(created_at=old_time)

        self.client.force_authenticate(user=self.admin1)
        # Dry run + retention override
        dry_resp = self.client.post(
            "/api/v1/bua/advanced/work-tables/clear/",
            {
                "dry_run": True,
                "stale_session_days": 7,
                "expired_lock_days": 7,
                "transfer_desk_days": 45,
            },
            format="json",
        )
        self.assertEqual(dry_resp.status_code, 200)
        dry = dry_resp.json()
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["policy"]["transfer_desk_days"], 45)
        self.assertGreaterEqual(dry["total_eligible"], 2)
        pending_td = next(c for c in dry["categories"] if c["key"] == "TRANSFER_DESK")
        self.assertFalse(pending_td["implemented"])
        self.assertIsNone(pending_td["eligible_count"])

        # Real execution requires confirmation
        noconfirm = self.client.post(
            "/api/v1/bua/advanced/work-tables/clear/",
            {"dry_run": False, "confirm_execute": False},
            format="json",
        )
        self.assertEqual(noconfirm.status_code, 400)

        exec_resp = self.client.post(
            "/api/v1/bua/advanced/work-tables/clear/",
            {"dry_run": False, "confirm_execute": True, "comment": "Cleanup test"},
            format="json",
        )
        self.assertEqual(exec_resp.status_code, 200)
        self.assertTrue(exec_resp.json()["executed"])
        self.assertFalse(OperatorSession.objects.filter(pk=stale_sess.pk).exists())
        self.assertTrue(OperatorSession.objects.filter(pk=active_sess.pk).exists())
        self.assertFalse(BusinessUnitOperationLock.objects.filter(pk=old_lock.pk).exists())

    def test_housekeeping_sweeps_stale_sessions_draining_units_and_expired_locks(self):
        draining_bu = BusinessUnit.objects.create(
            domain=self.domain1,
            group=self.grp_live,
            code="DRN",
            name="Draining Unit",
            connection_status=ConnectionStatus.GOING_OFFLINE,
        )
        stale = OperatorSession.objects.create(
            user=self.finance1,
            domain=self.domain1,
            business_unit=draining_bu,
            session_scope=SessionScope.BUSINESS_UNIT,
            is_active=True,
        )
        OperatorSession.objects.filter(pk=stale.pk).update(last_heartbeat_at=timezone.now() - timedelta(minutes=30))

        expired_lock = BusinessUnitOperationLock.objects.create(
            domain=self.domain1,
            business_unit=draining_bu,
            operation_type=OperationLockType.MOVE,
            locked_by=self.admin1,
            expires_at=timezone.now() - timedelta(minutes=5),
            is_active=True,
        )

        self.client.force_authenticate(user=self.admin1)
        prev = self.client.get("/api/v1/bua/advanced/housekeeping/")
        self.assertEqual(prev.status_code, 200)

        run_resp = self.client.post("/api/v1/bua/advanced/housekeeping/", {"comment": "Nightly sweep"}, format="json")
        self.assertEqual(run_resp.status_code, 200)
        self.assertGreaterEqual(run_resp.json()["total_processed"], 2)

        draining_bu.refresh_from_db()
        expired_lock.refresh_from_db()
        self.assertEqual(draining_bu.connection_status, ConnectionStatus.OFFLINE)
        self.assertFalse(expired_lock.is_active)

    def test_base_language_amend_and_update_descriptions_preserves_custom_by_default(self):
        self.client.force_authenticate(user=self.admin1)

        # 1. Save custom French system description
        save_resp = self.client.post(
            "/api/v1/bua/advanced/language/descriptions/",
            {
                "language_code": "fr-FR",
                "object_type": LocalizationObjectType.SYSTEM_DESCRIPTION,
                "object_key": "BUA_TITLE",
                "description": "Mon Portefeuille Entreprise Custom",
                "is_user_custom": True,
            },
            format="json",
        )
        self.assertEqual(save_resp.status_code, 201)

        # 2. Amend Domain Base Language to fr-FR (with unit propagation)
        amend_resp = self.client.post(
            "/api/v1/bua/advanced/language/amend-base/",
            {
                "language_code": "fr-FR",
                "language_description": "French (France)",
                "propagate_to_units": True,
                "confirm_change": True,
                "comment": "Switch Domain to French",
            },
            format="json",
        )
        self.assertEqual(amend_resp.status_code, 200)
        self.domain1.refresh_from_db()
        self.bu1.refresh_from_db()
        self.assertEqual(self.domain1.language_code, "fr-FR")
        self.assertEqual(self.bu1.language_code, "fr-FR")

        # 3. Preview update base descriptions WITHOUT overwriting custom
        prev_resp = self.client.post(
            "/api/v1/bua/advanced/language/update-descriptions/",
            {"target_language_code": "fr-FR", "overwrite_custom": False, "preview": True},
            format="json",
        )
        self.assertEqual(prev_resp.status_code, 200)
        self.assertEqual(prev_resp.json()["counts"]["custom_preserved"], 1)

        # Execute refresh preserving custom
        exec_preserve = self.client.post(
            "/api/v1/bua/advanced/language/update-descriptions/",
            {"target_language_code": "fr-FR", "overwrite_custom": False, "preview": False},
            format="json",
        )
        self.assertEqual(exec_preserve.status_code, 200)
        custom_row = LocalizationText.objects.get(
            domain=self.domain1,
            language_code="fr-FR",
            object_type=LocalizationObjectType.SYSTEM_DESCRIPTION,
            object_key="BUA_TITLE",
        )
        self.assertEqual(custom_row.description, "Mon Portefeuille Entreprise Custom")
        self.assertTrue(custom_row.is_user_custom)

        # Overwrite requires confirmation
        blocked_ov = self.client.post(
            "/api/v1/bua/advanced/language/update-descriptions/",
            {"target_language_code": "fr-FR", "overwrite_custom": True, "confirm_overwrite": False},
            format="json",
        )
        self.assertEqual(blocked_ov.status_code, 400)

        exec_ov = self.client.post(
            "/api/v1/bua/advanced/language/update-descriptions/",
            {"target_language_code": "fr-FR", "overwrite_custom": True, "confirm_overwrite": True},
            format="json",
        )
        self.assertEqual(exec_ov.status_code, 200)
        custom_row.refresh_from_db()
        self.assertFalse(custom_row.is_user_custom)
        self.assertNotEqual(custom_row.description, "Mon Portefeuille Entreprise Custom")

    def test_recreate_foreign_keys_allows_domain_and_bu_blocks_group_and_enforces_security(self):
        self.client.force_authenticate(user=self.admin1)

        # Group scope explicitly blocked
        grp_resp = self.client.post(
            "/api/v1/bua/advanced/foreign-keys/recreate/",
            {"scope_type": "GROUP", "group_id": str(self.grp_live.id)},
            format="json",
        )
        self.assertEqual(grp_resp.status_code, 400)

        # Domain & Single BU allowed
        dom_resp = self.client.post(
            "/api/v1/bua/advanced/foreign-keys/recreate/",
            {"scope_type": "DOMAIN"},
            format="json",
        )
        self.assertEqual(dom_resp.status_code, 200)
        self.assertGreater(dom_resp.json()["total_expected"], 0)

        bu_resp = self.client.post(
            "/api/v1/bua/advanced/foreign-keys/recreate/",
            {"scope_type": "BUSINESS_UNIT", "business_unit_id": str(self.bu1.id)},
            format="json",
        )
        self.assertEqual(bu_resp.status_code, 200)
        self.assertEqual(bu_resp.json()["target_code"], "BUA")

        # Cross-tenant admin blocked
        self.client.force_authenticate(user=self.admin2)
        cross_resp = self.client.post(
            "/api/v1/bua/advanced/referential-integrity/",
            {"organization_id": str(self.org1.id), "scope_type": "DOMAIN"},
            format="json",
        )
        self.assertEqual(cross_resp.status_code, 403)

        # Non-admin financial user blocked
        self.client.force_authenticate(user=self.finance1)
        fin_resp = self.client.post(
            "/api/v1/bua/advanced/housekeeping/",
            {},
            format="json",
        )
        self.assertEqual(fin_resp.status_code, 403)
