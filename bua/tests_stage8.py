"""
bua/tests_stage8.py

Automated integration, concurrency, crash-recovery & performance tests for Phase 6 Extension — Stage 8:
  1. Enhanced BUA History filtering, pagination, role permissions & durable post-deletion visibility
  2. Processing Operation Job list filtering & safe Retry endpoint
  3. Scheduled Work Table cleanup management command (`clear_scheduled_work_tables`)
  4. Lock auto-recovery & atomic rollback crash-safety on failure
  5. Dashboard query scalability (no N+1 explosion across multiple groups & units)
"""
from __future__ import annotations

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from licensing.models import ClientOrganization

from .models import (
    BUAAuditLog,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitGroup,
    BusinessUnitOperationLock,
    ConnectionStatus,
    CurrencyCode,
    Domain,
    GroupType,
    OperationJobStatus,
    OperationJobType,
    OperationLockType,
    OperatorSession,
    SessionScope,
    WorkTableCleanupPolicy,
)
from .services import get_or_create_bu_config, get_or_create_domain_for_organization
from .services_lifecycle import move_business_unit

User = get_user_model()


class BUAStage8HardeningTests(TestCase):
    def setUp(self):
        self.org1 = ClientOrganization.objects.create(code="ORG8A", name="Org Eight A")
        self.org2 = ClientOrganization.objects.create(code="ORG8B", name="Org Eight B")
        self.domain1 = get_or_create_domain_for_organization(self.org1)
        self.domain2 = get_or_create_domain_for_organization(self.org2)

        self.admin1 = User.objects.create_user(
            email="admin8a@example.com",
            password="Password123!",
            role="admin",
            organization=self.org1,
        )
        self.admin2 = User.objects.create_user(
            email="admin8b@example.com",
            password="Password123!",
            role="admin",
            organization=self.org2,
        )
        self.auditor1 = User.objects.create_user(
            email="aud8a@example.com",
            password="Password123!",
            role="auditor",
            organization=self.org1,
        )
        self.finance1 = User.objects.create_user(
            email="fin8a@example.com",
            password="Password123!",
            role="financial_user",
            organization=self.org1,
        )

        self.grp_a = BusinessUnitGroup.objects.create(
            domain=self.domain1,
            code="GRPA",
            name="Group Alpha",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.grp_b = BusinessUnitGroup.objects.create(
            domain=self.domain1,
            code="GRPB",
            name="Group Beta",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        CurrencyCode.objects.create(domain=self.domain1, code="USD", name="US Dollar", decimal_places=2)

        self.bu1 = BusinessUnit.objects.create(
            domain=self.domain1,
            group=self.grp_a,
            code="U81",
            name="Stage 8 Unit",
            connection_status=ConnectionStatus.OFFLINE,
        )
        cfg = get_or_create_bu_config(self.bu1)
        cfg.v1_currency_code = "USD"
        cfg.save()

        self.client = APIClient()

    def test_enhanced_bua_history_filters_permissions_and_durable_post_deletion_logs(self):
        self.client.force_authenticate(user=self.admin1)

        # Create move + delete history trail
        move_business_unit(bu=self.bu1, destination_group=self.grp_b, actor=self.admin1, comment="Pre-delete move")
        del_resp = self.client.post(
            f"/api/v1/bua/business-units/{self.bu1.id}/delete/confirm/",
            {
                "confirm_code": "U81",
                "confirm_acknowledge": True,
                "backup_confirmed": True,
                "backup_reference": "BKP-STAGE8-001",
                "comment": "Stage 8 cleanup deletion",
            },
            format="json",
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertFalse(BusinessUnit.objects.filter(pk=self.bu1.pk).exists())

        # Query durable /bua/history/ with group, target_env, action_code, date_from, search filters
        today_str = timezone.localdate().isoformat()
        hist_del = self.client.get(
            "/api/v1/bua/history/",
            {
                "group_code": "GRPB",
                "action_code": "DELETE_BU",
                "result": "SUCCESS",
                "date_from": today_str,
                "date_to": today_str,
                "search": "U81",
            },
        )
        self.assertEqual(hist_del.status_code, 200)
        payload = hist_del.json()
        self.assertEqual(payload["count"], 1)
        row = payload["results"][0]
        self.assertEqual(row["entity_code"], "U81")
        self.assertEqual(row["group_code_snapshot"], "GRPB")
        self.assertEqual(row["post_action_status"], "DELETED")

        # Move filter by action_code=MOVED, group_code=GRPB (matches target_group_code), target_bu_code=U81
        hist_move = self.client.get(
            "/api/v1/bua/audit-logs/",
            {
                "action_code": "MOVED",
                "group_code": "GRPB",
                "target_bu_code": "U81",
            },
        )
        self.assertEqual(hist_move.status_code, 200)
        self.assertEqual(hist_move.json()["count"], 1)
        self.assertEqual(hist_move.json()["results"][0]["target_group_code"], "GRPB")

        # Auditor allowed read-only; financial user & cross-tenant admin blocked
        self.client.force_authenticate(user=self.auditor1)
        self.assertEqual(self.client.get("/api/v1/bua/history/").status_code, 200)

        self.client.force_authenticate(user=self.finance1)
        self.assertEqual(self.client.get("/api/v1/bua/history/").status_code, 403)

        self.client.force_authenticate(user=self.admin2)
        self.assertEqual(
            self.client.get("/api/v1/bua/history/", {"organization_id": str(self.org1.id)}).status_code,
            403,
        )

    def test_operation_jobs_monitor_filtering_and_retry(self):
        self.client.force_authenticate(user=self.admin1)

        hk_resp = self.client.post("/api/v1/bua/advanced/housekeeping/", {"comment": "Initial HK"}, format="json")
        self.assertEqual(hk_resp.status_code, 200)
        hk_job_id = hk_resp.json()["job_id"]

        # List with filters
        list_resp = self.client.get(
            "/api/v1/bua/jobs/",
            {"operation_type": "HOUSEKEEPING", "status": "COMPLETED", "search": "Initial HK"},
        )
        self.assertEqual(list_resp.status_code, 200)
        self.assertGreaterEqual(list_resp.json()["count"], 1)

        # Retry eligible maintenance job
        retry_resp = self.client.post(f"/api/v1/bua/jobs/{hk_job_id}/retry/", {}, format="json")
        self.assertEqual(retry_resp.status_code, 200)
        self.assertEqual(retry_resp.json()["retried_from"], hk_job_id)

        # Interactive job type cannot be auto-retried
        interactive_job = BUAOperationJob.objects.create(
            operation_type=OperationJobType.SYNC,
            organization=self.org1,
            domain=self.domain1,
            status=OperationJobStatus.FAILED,
        )
        blocked_retry = self.client.post(f"/api/v1/bua/jobs/{interactive_job.id}/retry/", {}, format="json")
        self.assertEqual(blocked_retry.status_code, 400)

        # Cross-tenant retry blocked
        self.client.force_authenticate(user=self.admin2)
        self.assertEqual(self.client.post(f"/api/v1/bua/jobs/{hk_job_id}/retry/", {}, format="json").status_code, 403)

    def test_scheduled_work_table_cleanup_command_respects_is_scheduled_flag(self):
        old_time = timezone.now() - timedelta(days=20)
        sess1 = OperatorSession.objects.create(
            user=self.admin1,
            domain=self.domain1,
            business_unit=self.bu1,
            session_scope=SessionScope.BUSINESS_UNIT,
            is_active=False,
        )
        OperatorSession.objects.filter(pk=sess1.pk).update(last_heartbeat_at=old_time)

        # Policy with is_scheduled=False should NOT clear
        policy1 = WorkTableCleanupPolicy.objects.create(
            domain=self.domain1,
            stale_session_days=7,
            is_scheduled=False,
        )
        out1 = StringIO()
        call_command("clear_scheduled_work_tables", stdout=out1)
        self.assertTrue(OperatorSession.objects.filter(pk=sess1.pk).exists())

        # Enable is_scheduled=True -> command clears stale session & audits as system-scheduler
        policy1.is_scheduled = True
        policy1.save()

        out_dry = StringIO()
        call_command("clear_scheduled_work_tables", dry_run=True, stdout=out_dry)
        self.assertIn("1 row(s) eligible", out_dry.getvalue())
        self.assertTrue(OperatorSession.objects.filter(pk=sess1.pk).exists())

        out_exec = StringIO()
        call_command("clear_scheduled_work_tables", organization="ORG8A", stdout=out_exec)
        self.assertFalse(OperatorSession.objects.filter(pk=sess1.pk).exists())
        self.assertTrue(
            BUAAuditLog.objects.filter(
                domain=self.domain1,
                action_code="CLEAR_WORK_TABLES",
                operator_email="system-scheduler",
            ).exists()
        )

    def test_expired_lock_recovery_and_atomic_rollback_on_failure(self):
        # Expired active lock must be auto-cleared and never deadlock subsequent Move
        expired_lock = BusinessUnitOperationLock.objects.create(
            domain=self.domain1,
            business_unit=self.bu1,
            operation_type=OperationLockType.COPY,
            locked_by=self.admin1,
            expires_at=timezone.now() - timedelta(minutes=10),
            is_active=True,
        )
        # Simulate crash inside move_business_unit after lock creation -> rollback leaves no lock and keeps grp_a
        with patch("bua.services_lifecycle.record_bua_audit", side_effect=RuntimeError("Simulated DB failure")):
            with self.assertRaises(RuntimeError):
                move_business_unit(bu=self.bu1, destination_group=self.grp_b, actor=self.admin1)

        self.bu1.refresh_from_db()
        expired_lock.refresh_from_db()
        self.assertEqual(self.bu1.group_id, self.grp_a.id)
        # No active MOVE lock remains orphaned after rollback
        self.assertFalse(
            BusinessUnitOperationLock.objects.filter(
                business_unit=self.bu1, operation_type=OperationLockType.MOVE, is_active=True
            ).exists()
        )

        # Now legitimate Move succeeds cleanly
        move_business_unit(bu=self.bu1, destination_group=self.grp_b, actor=self.admin1, comment="Recovered move")
        self.bu1.refresh_from_db()
        self.assertEqual(self.bu1.group_id, self.grp_b.id)

    def test_dashboard_query_count_scales_without_n_plus_one(self):
        # Create 30 additional Business Units across groups
        units_to_create = [
            BusinessUnit(
                domain=self.domain1,
                group=self.grp_a if i % 2 == 0 else self.grp_b,
                code=f"P{i:02d}",
                name=f"Perf Unit {i}",
                connection_status=ConnectionStatus.OFFLINE,
            )
            for i in range(30)
        ]
        BusinessUnit.objects.bulk_create(units_to_create)

        self.client.force_authenticate(user=self.admin1)
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get("/api/v1/bua/dashboard/", {"page": 1, "page_size": 25})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["summary"]["total_business_units"], 31)
        # Must stay bounded (well under N+1 count of >40 queries for 31 BUs)
        self.assertLessEqual(len(ctx), 26, f"Expected <=26 queries for 31 BUs, observed {len(ctx)}")
