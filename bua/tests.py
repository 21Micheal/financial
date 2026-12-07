"""Automated tests for Phase 1 — Business Unit Administration Dashboard."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role, User
from bua.models import (
    AuditEntityType,
    BUAAuditLog,
    BusinessUnit,
    BusinessUnitGroup,
    BusinessUnitUserAccess,
    ConnectionStatus,
    ConnectivityStatus,
    DataAccessGroup,
    DataAccessGroupMember,
    Domain,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
    OperatorSession,
)
from bua.services import get_or_create_domain_for_organization
from licensing.models import ClientOrganization


@override_settings(BUA_SESSION_IDLE_TIMEOUT_SECONDS=300)
class BUAPhase1Tests(TestCase):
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

        self.platform_admin = User.objects.create_user(
            email="platform@flaxem.test",
            password="secret-pass-123",
            first_name="Pat",
            last_name="Platform",
            role=Role.PLATFORM_ADMIN,
            organization=self.org_a,
            is_staff=True,
            is_superuser=True,
        )
        self.admin_a = User.objects.create_user(
            email="admin@acme.test",
            password="secret-pass-123",
            first_name="Ada",
            last_name="Acme",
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

        # Create groups out of alphabetical order to verify sorting
        self.group_z = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="Z-STORE",
            name="Zeta Store",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.group_a = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="A-LIVE",
            name="Alpha Live",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
            ssc_active=True,
        )

        # Create BUs out of alphabetical order
        self.bu_ops = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.group_a,
            code="OPS",
            name="Operations",
            connection_status=ConnectionStatus.ONLINE,
            sync_required=True,
            sync_reason="Domain chart sync pending",
            ssc_active=True,
        )
        self.bu_fin = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.group_a,
            code="FIN",
            name="Finance HQ",
            connection_status=ConnectionStatus.ONLINE,
        )
        self.bu_store_fin = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.group_z,
            code="FIN",
            name="Finance HQ Copy",
            connection_status=ConnectionStatus.OFFLINE,
        )

    def test_one_domain_per_organization_and_cross_org_duplicate_live_codes(self):
        self.assertEqual(Domain.objects.filter(organization=self.org_a).count(), 1)
        self.assertEqual(Domain.objects.filter(organization=self.org_b).count(), 1)

        # Org B can also have a LIVE BU with code 'FIN'
        group_b = BusinessUnitGroup.objects.create(
            domain=self.domain_b,
            code="B-LIVE",
            name="Beta Live",
            group_type=GroupType.LIVE,
        )
        bu_b = BusinessUnit.objects.create(
            domain=self.domain_b,
            group=group_b,
            code="FIN",
            name="Beta Finance",
        )
        self.assertEqual(bu_b.code, "FIN")

        # Same Domain LIVE group cannot duplicate 'FIN'
        group_a2 = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="A-LIVE-2",
            name="Alpha Live 2",
            group_type=GroupType.LIVE,
        )
        with self.assertRaises(IntegrityError):
            BusinessUnit.objects.create(
                domain=self.domain_a,
                group=group_a2,
                code="FIN",
                name="Duplicate Live FIN",
            )

    def test_bu_code_validation_and_transaction_delete_guard(self):
        for bad_code in ("1AB", "AB", "ABCD", "ZZZ", "zzz", "A-1"):
            with self.assertRaises(ValidationError, msg=f"Code {bad_code} should fail"):
                BusinessUnit.objects.create(
                    domain=self.domain_a,
                    group=self.group_a,
                    code=bad_code,
                    name="Invalid",
                )

        # Destructive delete blocked when transactions exist
        self.bu_fin.has_posted_transactions = True
        self.bu_fin.save(update_fields=["has_posted_transactions"])
        with self.assertRaises(ValidationError):
            self.bu_fin.delete()

    def test_100_business_unit_group_limit_enforced(self):
        bulk_group = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="CAP100",
            name="Capacity Group",
            group_type=GroupType.LIVE,
        )
        # Generate 100 valid 3-char codes (A00..A99)
        for idx in range(MAX_BUSINESS_UNITS_PER_GROUP):
            BusinessUnit.objects.create(
                domain=self.domain_a,
                group=bulk_group,
                code=f"A{idx:02d}",
                name=f"Unit {idx:02d}",
            )
        self.assertEqual(bulk_group.business_units.count(), 100)

        with self.assertRaises(ValidationError):
            BusinessUnit.objects.create(
                domain=self.domain_a,
                group=bulk_group,
                code="B00",
                name="Unit 101",
            )

        self.client.force_authenticate(user=self.admin_a)
        resp = self.client.get("/api/v1/bua/dashboard/?search=Capacity")
        self.assertEqual(resp.status_code, 200)
        cap_grp_data = resp.data["groups"][0]
        self.assertEqual(cap_grp_data["business_unit_count"], 100)
        self.assertNotIn("create_bu", cap_grp_data["allowed_actions"])

    def test_dashboard_ordering_filtering_and_ssc_separation(self):
        self.client.force_authenticate(user=self.admin_a)
        resp = self.client.get("/api/v1/bua/dashboard/")
        self.assertEqual(resp.status_code, 200)

        # Domain first
        self.assertEqual(resp.data["domain"]["entity_type"], "DOMAIN")
        self.assertEqual(resp.data["domain"]["organization_id"], str(self.org_a.id))

        # Groups alphabetically: Alpha Live before Zeta Store
        groups = resp.data["groups"]
        self.assertEqual([g["name"] for g in groups], ["Alpha Live", "Zeta Store"])

        # BUs alphabetically within Alpha Live: FIN before OPS
        self.assertEqual([u["code"] for u in groups[0]["business_units"]], ["FIN", "OPS"])

        # SSC flag enabled must NOT falsely report CONNECTED
        ops_data = groups[0]["business_units"][1]
        self.assertTrue(ops_data["ssc_active"])
        self.assertEqual(ops_data["ssc_connectivity_status"], ConnectivityStatus.CONFIGURED_DISCONNECTED)
        self.assertTrue(ops_data["synchronisation_required"])

        # Filter by group_type=STORE and sync_required=true
        resp_store = self.client.get("/api/v1/bua/dashboard/?group_type=STORE")
        self.assertEqual([g["code"] for g in resp_store.data["groups"]], ["Z-STORE"])

        resp_sync = self.client.get("/api/v1/bua/dashboard/?sync_required=true")
        self.assertEqual(len(resp_sync.data["groups"]), 1)
        self.assertEqual(resp_sync.data["groups"][0]["business_units"][0]["code"], "OPS")

    def test_active_operator_counts_distinct_and_stale_sweep(self):
        self.client.force_authenticate(user=self.admin_a)

        # Connect admin_a to BUA and TWO business units in group_a simultaneously
        self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {"session_key": "tab-1", "organization_id": str(self.org_a.id)},
            format="json",
        )
        r1 = self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {
                "session_key": "tab-1",
                "organization_id": str(self.org_a.id),
                "business_unit_id": str(self.bu_fin.id),
            },
            format="json",
        )
        self.assertEqual(r1.status_code, 200)
        r2 = self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {
                "session_key": "tab-1",
                "organization_id": str(self.org_a.id),
                "business_unit_id": str(self.bu_ops.id),
            },
            format="json",
        )
        self.assertEqual(r2.status_code, 200)

        # Create a stale session for finance_a (older than 300s)
        OperatorSession.objects.create(
            user=self.finance_a,
            domain=self.domain_a,
            group=self.group_a,
            business_unit=self.bu_fin,
            session_key="stale-tab",
            last_heartbeat_at=timezone.now() - timedelta(seconds=600),
            is_active=True,
        )

        dash = self.client.get("/api/v1/bua/dashboard/").data
        # Group A and Domain A must each count admin_a ONCE (not 2!), and exclude stale finance_a
        self.assertEqual(dash["domain"]["active_operators"], 1)
        self.assertEqual(dash["groups"][0]["active_operators"], 1)
        self.assertEqual(dash["groups"][0]["business_units"][0]["active_operators"], 1)
        self.assertEqual(dash["groups"][0]["business_units"][1]["active_operators"], 1)

    def test_status_transitions_offline_rejection_and_going_offline_drain(self):
        self.client.force_authenticate(user=self.admin_a)

        # Offline BU rejects connections
        r_off = self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {
                "session_key": "tab-1",
                "organization_id": str(self.org_a.id),
                "business_unit_id": str(self.bu_store_fin.id),
            },
            format="json",
        )
        self.assertEqual(r_off.status_code, 423)

        # Connect to bu_fin
        self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {
                "session_key": "tab-fin",
                "organization_id": str(self.org_a.id),
                "business_unit_id": str(self.bu_fin.id),
            },
            format="json",
        )

        # Direct OFFLINE without force_disconnect is blocked (409)
        r_block = self.client.post(
            f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_fin.id}/status/",
            {"status": "OFFLINE", "comment": "Maintenance"},
            format="json",
        )
        self.assertEqual(r_block.status_code, 409)

        # Transition to GOING_OFFLINE succeeds while operator remains active
        r_going = self.client.post(
            f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_fin.id}/status/",
            {"status": "GOING_OFFLINE", "comment": "Draining sessions"},
            format="json",
        )
        self.assertEqual(r_going.status_code, 200)
        self.assertEqual(r_going.data["status"], ConnectionStatus.GOING_OFFLINE)

        # New connections are rejected while GOING_OFFLINE
        r_new = self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {
                "session_key": "tab-new",
                "organization_id": str(self.org_a.id),
                "business_unit_id": str(self.bu_fin.id),
            },
            format="json",
        )
        self.assertEqual(r_new.status_code, 423)

        # Disconnecting last active operator completes GOING_OFFLINE -> OFFLINE
        self.client.post(
            "/api/v1/bua/sessions/disconnect/",
            {
                "session_key": "tab-fin",
                "organization_id": str(self.org_a.id),
                "business_unit_id": str(self.bu_fin.id),
            },
            format="json",
        )
        self.bu_fin.refresh_from_db()
        self.assertEqual(self.bu_fin.connection_status, ConnectionStatus.OFFLINE)

    def test_tenant_isolation_and_role_permissions_and_audit_immutability(self):
        # Org A admin cannot access Org B Domain
        self.client.force_authenticate(user=self.admin_a)
        r_cross = self.client.get(f"/api/v1/bua/dashboard/?organization_id={self.org_b.id}")
        self.assertEqual(r_cross.status_code, 403)

        # Platform admin CAN access Org B and gets audited as cross-org
        self.client.force_authenticate(user=self.platform_admin)
        r_plat = self.client.get(f"/api/v1/bua/dashboard/?organization_id={self.org_b.id}")
        self.assertEqual(r_plat.status_code, 200)
        self.assertTrue(
            BUAAuditLog.objects.filter(
                domain=self.domain_b,
                action_code="CROSS_ORG_VIEW",
                is_cross_organization=True,
            ).exists()
        )

        # Authorize finance_a ONLY for bu_fin via DataAccessGroup, and auditor_a for bu_ops
        dag = DataAccessGroup.objects.create(domain=self.domain_a, code="DAG-FIN", name="Finance Access")
        DataAccessGroupMember.objects.create(data_access_group=dag, user=self.finance_a)
        self.bu_fin.data_access_group = dag
        self.bu_fin.save()

        BusinessUnitUserAccess.objects.create(
            business_unit=self.bu_ops, user=self.auditor_a, read_only=True
        )

        # financial_user sees only bu_fin (LIVE), cannot mutate status or read audit logs
        self.client.force_authenticate(user=self.finance_a)
        fin_dash = self.client.get("/api/v1/bua/dashboard/")
        self.assertEqual(fin_dash.status_code, 200)
        fin_codes = [
            u["code"] for g in fin_dash.data["groups"] for u in g["business_units"]
        ]
        self.assertEqual(fin_codes, ["FIN"])
        self.assertFalse(fin_dash.data["permissions"]["can_change_status"])
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_fin.id}/status/",
                {"status": "OFFLINE"},
                format="json",
            ).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/v1/bua/audit-logs/").status_code, 403)

        # auditor sees only bu_ops (read-only), CAN read audit logs, cannot mutate status
        self.client.force_authenticate(user=self.auditor_a)
        aud_dash = self.client.get("/api/v1/bua/dashboard/")
        self.assertEqual(aud_dash.status_code, 200)
        aud_codes = [
            u["code"] for g in aud_dash.data["groups"] for u in g["business_units"]
        ]
        self.assertEqual(aud_codes, ["OPS"])
        self.assertTrue(aud_dash.data["permissions"]["is_read_only"])
        self.assertEqual(self.client.get("/api/v1/bua/audit-logs/").status_code, 200)
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_ops.id}/status/",
                {"status": "OFFLINE"},
                format="json",
            ).status_code,
            403,
        )

        # Audit log immutability
        log_entry = BUAAuditLog.objects.first()
        self.assertIsNotNone(log_entry)
        with self.assertRaises(ValueError):
            log_entry.comment = "tampered"
            log_entry.save()
        with self.assertRaises(ValueError):
            log_entry.delete()
