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
    SetupStatus,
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


@override_settings(BUA_SESSION_IDLE_TIMEOUT_SECONDS=300)
class BUAPhase2Tests(TestCase):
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

        self.live_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="LIVE-1",
            name="Primary Live",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.live_grp_2 = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="LIVE-2",
            name="Secondary Live",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.store_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="STORE-1",
            name="Archive Store",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )
        self.source_bu = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="FIN",
            name="Corporate Finance",
            description="Main corporate ledger",
            connection_status=ConnectionStatus.ONLINE,
            setup_status="READY",
            has_posted_transactions=True,
            ssc_active=True,
        )

    def test_create_and_amend_groups_including_packed_store_and_safeguards(self):
        self.client.force_authenticate(user=self.admin_a)

        # Create Packed Store group (captures domain snapshot)
        r_pack = self.client.post(
            "/api/v1/bua/groups/",
            {
                "code": "pack-1",
                "name": "Packed Templates",
                "group_type": "PACKED_STORE",
                "comment": "Initial packed store",
            },
            format="json",
        )
        self.assertEqual(r_pack.status_code, 201, r_pack.data)
        packed = BusinessUnitGroup.objects.get(id=r_pack.data["id"])
        self.assertEqual(packed.code, "PACK-1")
        self.assertEqual(packed.connection_status, ConnectionStatus.OFFLINE)
        self.assertEqual(packed.domain_snapshot.get("domain_code"), "DOMAIN")

        # Duplicate group code rejected (409)
        r_dup = self.client.post(
            "/api/v1/bua/groups/",
            {"code": "PACK-1", "name": "Another Name", "group_type": "STORE"},
            format="json",
        )
        self.assertEqual(r_dup.status_code, 409)

        # Cannot change group_type of live_grp when child BU has posted transactions
        r_block = self.client.patch(
            f"/api/v1/bua/groups/{self.live_grp.id}/",
            {"group_type": "STORE", "comment": "Try downgrade"},
            format="json",
        )
        self.assertEqual(r_block.status_code, 409)

        # Amending name succeeds and audits previous/new values
        r_ok = self.client.patch(
            f"/api/v1/bua/groups/{self.store_grp.id}/",
            {"name": "Historical Archive Store", "comment": "Renamed store"},
            format="json",
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(
            BUAAuditLog.objects.filter(
                entity_type=AuditEntityType.GROUP,
                entity_id=str(self.store_grp.id),
                action_code="AMEND_GROUP",
            ).exists()
        )

        # Org admin cannot create group in org_b
        r_cross = self.client.post(
            "/api/v1/bua/groups/",
            {
                "organization_id": str(self.org_b.id),
                "code": "B-LIVE",
                "name": "Beta Live",
                "group_type": "LIVE",
            },
            format="json",
        )
        self.assertEqual(r_cross.status_code, 403)

    def test_create_business_unit_validation_and_draft_readiness(self):
        self.client.force_authenticate(user=self.admin_a)

        # Invalid codes rejected (numeric start, ZZZ, wrong length)
        for bad in ("1AB", "ZZZ", "AB", "ABCD"):
            resp = self.client.post(
                "/api/v1/bua/business-units/",
                {"group_id": str(self.live_grp.id), "code": bad, "description": "Bad Unit"},
                format="json",
            )
            self.assertEqual(resp.status_code, 400, f"Expected 400 for {bad}, got {resp.data}")

        # Duplicate Live code 'FIN' rejected in another LIVE group of same Domain
        resp_dup = self.client.post(
            "/api/v1/bua/business-units/",
            {"group_id": str(self.live_grp_2.id), "code": "FIN", "description": "Duplicate FIN"},
            format="json",
        )
        self.assertEqual(resp_dup.status_code, 409)

        # Same code 'FIN' IS permitted in STORE group
        resp_store = self.client.post(
            "/api/v1/bua/business-units/",
            {"group_id": str(self.store_grp.id), "code": "fin", "description": "Store FIN"},
            format="json",
        )
        self.assertEqual(resp_store.status_code, 201, resp_store.data)
        self.assertEqual(resp_store.data["code"], "FIN")
        self.assertFalse(resp_store.data["is_live_environment"])

        # Valid Live creation starts in DRAFT + OFFLINE (not operationally ready)
        resp_ok = self.client.post(
            "/api/v1/bua/business-units/",
            {
                "group_id": str(self.live_grp.id),
                "code": "ops",
                "name": "Regional Ops",
                "description": "Operations unit",
                "comment": "Initial create",
            },
            format="json",
        )
        self.assertEqual(resp_ok.status_code, 201, resp_ok.data)
        self.assertEqual(resp_ok.data["code"], "OPS")
        self.assertEqual(resp_ok.data["setup_status"], "DRAFT")
        self.assertEqual(resp_ok.data["status"], "OFFLINE")
        self.assertFalse(resp_ok.data["is_operationally_ready"])

    def test_amend_business_unit_immutability_and_transaction_safeguards(self):
        self.client.force_authenticate(user=self.admin_a)

        # Code cannot be changed
        r_code = self.client.patch(
            f"/api/v1/bua/business-units/{self.source_bu.id}/",
            {"code": "NEW"},
            format="json",
        )
        self.assertEqual(r_code.status_code, 400)

        # Cannot move BU with posted transactions to STORE
        r_move = self.client.patch(
            f"/api/v1/bua/business-units/{self.source_bu.id}/",
            {"group_id": str(self.store_grp.id)},
            format="json",
        )
        self.assertEqual(r_move.status_code, 409)

        # Create clean DRAFT BU, verify cannot force READY in Phase 2, can move to INCOMPLETE
        draft_bu = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="TMP",
            name="Temp Unit",
            setup_status="DRAFT",
        )
        r_ready = self.client.patch(
            f"/api/v1/bua/business-units/{draft_bu.id}/",
            {"setup_status": "READY"},
            format="json",
        )
        self.assertEqual(r_ready.status_code, 400)

        r_amend = self.client.patch(
            f"/api/v1/bua/business-units/{draft_bu.id}/",
            {
                "name": "Temp Unit Amended",
                "setup_status": "INCOMPLETE",
                "comment": "Updated setup header",
            },
            format="json",
        )
        self.assertEqual(r_amend.status_code, 200)
        self.assertEqual(r_amend.data["name"], "Temp Unit Amended")
        self.assertEqual(r_amend.data["setup_status"], "INCOMPLETE")

    def test_controlled_copy_business_unit_and_non_admin_forbidden(self):
        self.client.force_authenticate(user=self.admin_a)

        # Copy Live FIN into Store with SAME code FIN, copying config ONLY (not transactions)
        r_copy = self.client.post(
            "/api/v1/bua/business-units/copy/",
            {
                "source_business_unit_id": str(self.source_bu.id),
                "destination_group_id": str(self.store_grp.id),
                "new_code": "FIN",
                "new_name": "FIN Store Copy",
                "copy_configuration": True,
                "copy_transaction_data": False,
                "comment": "Config-only backup",
            },
            format="json",
        )
        self.assertEqual(r_copy.status_code, 201, r_copy.data)
        self.assertEqual(r_copy.data["code"], "FIN")
        self.assertEqual(r_copy.data["status"], "OFFLINE")
        self.assertFalse(r_copy.data["is_live_environment"])
        self.assertFalse(r_copy.data["has_posted_transactions"])
        self.assertTrue(r_copy.data["synchronisation_required"])
        self.assertEqual(r_copy.data["copied_from_code"], "FIN")
        self.assertFalse(r_copy.data["copy_metadata"]["transaction_data_copied"])

        # Copying again into the same destination group with code FIN must NOT overwrite (409)
        r_overwrite = self.client.post(
            "/api/v1/bua/business-units/copy/",
            {
                "source_business_unit_id": str(self.source_bu.id),
                "destination_group_id": str(self.store_grp.id),
                "new_code": "FIN",
                "new_name": "Attempt Overwrite",
                "copy_configuration": True,
                "copy_transaction_data": False,
            },
            format="json",
        )
        self.assertEqual(r_overwrite.status_code, 409)

        # Copy into Packed Store with transaction data enabled
        packed_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="PACK-ARC",
            name="Packed Archive",
            group_type=GroupType.PACKED_STORE,
        )
        r_pack_copy = self.client.post(
            "/api/v1/bua/business-units/copy/",
            {
                "source_business_unit_id": str(self.source_bu.id),
                "destination_group_id": str(packed_grp.id),
                "new_code": "FIN",
                "new_name": "FIN Packed Snapshot",
                "copy_configuration": True,
                "copy_transaction_data": True,
            },
            format="json",
        )
        self.assertEqual(r_pack_copy.status_code, 201, r_pack_copy.data)
        self.assertTrue(r_pack_copy.data["has_posted_transactions"])
        self.assertTrue(r_pack_copy.data["copy_metadata"]["transaction_data_copied"])
        packed_grp.refresh_from_db()
        self.assertEqual(packed_grp.domain_snapshot.get("domain_code"), "DOMAIN")

        # Non-admin roles (financial_user & auditor) cannot create, amend, or copy
        for role_user in (self.finance_a, self.auditor_a):
            self.client.force_authenticate(user=role_user)
            self.assertEqual(
                self.client.post(
                    "/api/v1/bua/groups/",
                    {"code": "X1", "name": "X1", "group_type": "LIVE"},
                    format="json",
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    "/api/v1/bua/business-units/",
                    {"group_id": str(self.live_grp.id), "code": "NEW", "description": "No"},
                    format="json",
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    "/api/v1/bua/business-units/copy/",
                    {
                        "source_business_unit_id": str(self.source_bu.id),
                        "destination_group_id": str(self.store_grp.id),
                        "new_code": "CPY",
                        "new_name": "No",
                    },
                    format="json",
                ).status_code,
                403,
            )


class BUAPhase3Tests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.org = ClientOrganization.objects.create(
            name="Acme Corp", code="acme", contact_email="ops@acme.test"
        )
        self.domain = get_or_create_domain_for_organization(self.org)
        self.admin = User.objects.create_user(
            email="admin@acme.test",
            password="secret-pass-123",
            first_name="Ada",
            last_name="Admin",
            role=Role.ADMIN,
            organization=self.org,
        )
        self.auditor = User.objects.create_user(
            email="auditor@acme.test",
            password="secret-pass-123",
            first_name="Aud",
            last_name="Itor",
            role=Role.AUDITOR,
            organization=self.org,
        )
        self.live_grp = BusinessUnitGroup.objects.create(
            domain=self.domain,
            code="LIVE-1",
            name="Live Group",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.store_grp = BusinessUnitGroup.objects.create(
            domain=self.domain,
            code="ARC-1",
            name="Archive Group",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )
        self.bu_live = BusinessUnit.objects.create(
            domain=self.domain,
            group=self.live_grp,
            code="FIN",
            name="Finance Live",
        )
        self.bu_live_2 = BusinessUnit.objects.create(
            domain=self.domain,
            group=self.live_grp,
            code="OPS",
            name="Operations Live",
        )
        self.bu_archive = BusinessUnit.objects.create(
            domain=self.domain,
            group=self.store_grp,
            code="ARC",
            name="Finance Archive",
        )
        BusinessUnitUserAccess.objects.create(
            business_unit=self.bu_live, user=self.auditor, read_only=True
        )

    def test_save_reload_general_entries_space_separator_and_previews(self):
        self.client.force_authenticate(user=self.admin)

        resp = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {
                "header": {"name": "Finance HQ Setup", "description": "Primary ledger"},
                "general_entries": {
                    "pivot_currency": 2,
                    "primary_budget_ledger": "B",
                    "purchase_commitment_ledger": "C",
                    "expected_revenue_ledger": "D",
                    "max_periods": 13,
                    "form_background_color": "#EEF6FC",
                    "allow_duplicate_coa_names": True,
                    "allow_duplicate_customer_names": False,
                    "allow_duplicate_supplier_names": True,
                    "decimal_separator": ".",
                    "thousand_separator": " ",
                    "order_fulfilment_decimal_places": 3,
                    "date_format": "ORIENTAL",
                    "month_format": "ALPHABETICAL",
                    "date_separator": "-",
                    "payment_drive_path": "\\\\fileserver\\erp\\payments",
                },
                "comment": "Configured General Entries",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        ge = resp.data["general_entries"]
        self.assertEqual(ge["pivot_currency"], 2)
        self.assertEqual(ge["thousand_separator"], " ")
        self.assertEqual(ge["previews"]["sample_number"], "1 234 567.891")
        self.assertEqual(ge["previews"]["sample_date"], "2026-Mar-05")
        self.assertEqual(ge["payment_drive_warnings"], [])
        self.assertEqual(resp.data["header"]["setup_status"], "INCOMPLETE")

        # Non-admin user cannot view Payment Drive filesystem path
        self.client.force_authenticate(user=self.auditor)
        aud_resp = self.client.get(f"/api/v1/bua/business-units/{self.bu_live.id}/setup/")
        self.assertEqual(aud_resp.status_code, 200)
        self.assertTrue(aud_resp.data["general_entries"]["payment_drive_restricted"])
        self.assertIsNone(aud_resp.data["general_entries"]["payment_drive_path"])

    def test_pivot_currency_and_budget_ledger_rules(self):
        from bua.models import BusinessUnitConfig, CurrencyCode

        self.client.force_authenticate(user=self.admin)
        CurrencyCode.objects.create(domain=self.domain, code="EUR", name="Euro", decimal_places=2)

        # Value 4 / 5 cannot be pivot
        for bad_pivot in (4, 5, 3):
            r = self.client.patch(
                f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
                {"general_entries": {"pivot_currency": bad_pivot}},
                format="json",
            )
            self.assertEqual(r.status_code, 400, f"Pivot {bad_pivot} should be rejected")

        # When Value 3 is SECOND_BASE, pivot=3 is allowed and pivot=2 is rejected
        cfg = BusinessUnitConfig.objects.get(business_unit=self.bu_live)
        cfg.v3_value_type = "SECOND_BASE"
        cfg.v3_currency_code = "EUR"
        cfg.v3_post_rule = "ALWAYS_CALCULATED"
        cfg.save()

        r_p3 = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {"general_entries": {"pivot_currency": 3}},
            format="json",
        )
        self.assertEqual(r_p3.status_code, 200)

        r_p2_bad = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {"general_entries": {"pivot_currency": 2}},
            format="json",
        )
        self.assertEqual(r_p2_bad.status_code, 400)

        # Reporting Currency Value 3 cannot be pivot
        cfg.v3_value_type = "REPORTING"
        cfg.pivot_currency = 1
        cfg.save()
        r_rep = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {"general_entries": {"pivot_currency": 3}},
            format="json",
        )
        self.assertEqual(r_rep.status_code, 400)

        # Purchase Commitment / Expected Revenue cannot equal Primary Budget Ledger
        r_comm = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {
                "general_entries": {
                    "primary_budget_ledger": "B",
                    "purchase_commitment_ledger": "B",
                }
            },
            format="json",
        )
        self.assertEqual(r_comm.status_code, 400)

        r_rev = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {
                "general_entries": {
                    "primary_budget_ledger": "B",
                    "expected_revenue_ledger": "B",
                }
            },
            format="json",
        )
        self.assertEqual(r_rev.status_code, 400)

    def test_financial_calendar_precedence_and_decimal_reduction_guard(self):
        self.client.force_authenticate(user=self.admin)

        # Create active financial calendar with 52 weekly periods
        cal_resp = self.client.post(
            "/api/v1/bua/calendars/",
            {
                "code": "WK2026",
                "name": "Weekly 2026",
                "fiscal_year": 2026,
                "period_count": 52,
                "is_active": True,
            },
            format="json",
        )
        self.assertEqual(cal_resp.status_code, 201)

        r_link = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {
                "general_entries": {
                    "financial_calendar_id": cal_resp.data["id"],
                    "max_periods": 12,
                    "order_fulfilment_decimal_places": 3,
                }
            },
            format="json",
        )
        self.assertEqual(r_link.status_code, 200)
        self.assertTrue(r_link.data["general_entries"]["calendar_override_active"])
        self.assertEqual(r_link.data["general_entries"]["effective_max_periods"], 52)

        # Once transactions exist, reducing decimal places from 3 -> 2 is blocked (409)
        self.bu_live.has_posted_transactions = True
        self.bu_live.save(update_fields=["has_posted_transactions"])

        r_reduce = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {"general_entries": {"order_fulfilment_decimal_places": 2}},
            format="json",
        )
        self.assertEqual(r_reduce.status_code, 409)

        # Increasing 3 -> 4 is allowed
        r_inc = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {"general_entries": {"order_fulfilment_decimal_places": 4}},
            format="json",
        )
        self.assertEqual(r_inc.status_code, 200)

    def test_archiving_restrictions_and_payment_drive_validation(self):
        from bua.models import BusinessUnitConfig

        self.client.force_authenticate(user=self.admin)

        # Link bu_live -> bu_archive
        r_arc = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {"general_entries": {"archive_to_bu_id": str(self.bu_archive.id)}},
            format="json",
        )
        self.assertEqual(r_arc.status_code, 200)
        self.assertEqual(r_arc.data["general_entries"]["archive_to_bu_code"], "ARC")

        # Archive BU reports archive_from_bu_code == FIN
        arc_get = self.client.get(f"/api/v1/bua/business-units/{self.bu_archive.id}/setup/")
        self.assertEqual(arc_get.data["general_entries"]["archive_from_bu_code"], "FIN")

        # Cannot manually modify data_archived
        r_manual = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {"general_entries": {"data_archived": True}},
            format="json",
        )
        self.assertEqual(r_manual.status_code, 400)

        # Once system marks data_archived=True, archive pairing cannot be changed (409)
        cfg = BusinessUnitConfig.objects.get(business_unit=self.bu_live)
        cfg.data_archived = True
        cfg.save()

        r_change_arc = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live.id}/setup/",
            {"general_entries": {"archive_to_bu_id": None}},
            format="json",
        )
        self.assertEqual(r_change_arc.status_code, 409)

        # Payment drive rejects path traversal and warns on local path
        r_trav = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live_2.id}/setup/",
            {"general_entries": {"payment_drive_path": "/mnt/erp/../secret"}},
            format="json",
        )
        self.assertEqual(r_trav.status_code, 400)

        r_local = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu_live_2.id}/setup/",
            {"general_entries": {"payment_drive_path": "C:\\payments"}},
            format="json",
        )
        self.assertEqual(r_local.status_code, 200)
        self.assertTrue(len(r_local.data["warnings"]) >= 1)


class BUAPhase4Tests(TestCase):
    def setUp(self):
        from datetime import date
        from decimal import Decimal
        from bua.models import (
            AccountReference,
            AccountTypeChoice,
            CurrencyCode,
            CurrencyDailyRate,
            CurrencyPeriodRate,
        )

        self.client = APIClient()
        self.org = ClientOrganization.objects.create(
            name="Acme Corp", code="acme", contact_email="ops@acme.test"
        )
        self.domain = get_or_create_domain_for_organization(self.org)
        self.admin = User.objects.create_user(
            email="admin@acme.test",
            password="secret-pass-123",
            first_name="Ada",
            last_name="Admin",
            role=Role.ADMIN,
            organization=self.org,
        )
        self.live_grp = BusinessUnitGroup.objects.create(
            domain=self.domain,
            code="LIVE-1",
            name="Live Group",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.bu = BusinessUnit.objects.create(
            domain=self.domain,
            group=self.live_grp,
            code="FIN",
            name="Finance HQ",
            connection_status=ConnectionStatus.ONLINE,
        )
        self.usd = CurrencyCode.objects.create(domain=self.domain, code="USD", name="US Dollar", decimal_places=2)
        self.eur = CurrencyCode.objects.create(domain=self.domain, code="EUR", name="Euro", decimal_places=2)
        self.kes = CurrencyCode.objects.create(domain=self.domain, code="KES", name="Kenyan Shilling", decimal_places=2)
        self.jpy = CurrencyCode.objects.create(domain=self.domain, code="JPY", name="Japanese Yen", decimal_places=0)

        # Rates: USD -> EUR = 0.92, USD -> KES = 130.00, EUR -> KES = 141.30
        CurrencyPeriodRate.objects.create(
            domain=self.domain,
            from_currency="USD",
            to_currency="EUR",
            fiscal_year=2026,
            period_number=1,
            rate=Decimal("0.92000000"),
        )
        CurrencyDailyRate.objects.create(
            domain=self.domain,
            from_currency="USD",
            to_currency="KES",
            effective_date=date(2026, 3, 1),
            rate=Decimal("130.00000000"),
        )
        CurrencyDailyRate.objects.create(
            domain=self.domain,
            from_currency="EUR",
            to_currency="KES",
            effective_date=date(2026, 3, 1),
            rate=Decimal("141.30000000"),
        )

        # Accounts (including Memo account)
        self.acct_cr = AccountReference.objects.create(
            domain=self.domain,
            business_unit=self.bu,
            account_code="9901",
            name="Rounding Gain",
            account_type=AccountTypeChoice.REVENUE,
        )
        self.acct_dr = AccountReference.objects.create(
            domain=self.domain,
            business_unit=self.bu,
            account_code="9902",
            name="Rounding Loss",
            account_type=AccountTypeChoice.EXPENSE,
        )
        self.acct_memo = AccountReference.objects.create(
            domain=self.domain,
            business_unit=self.bu,
            account_code="MEMO1",
            name="Statistical Hours",
            account_type=AccountTypeChoice.MEMO,
            is_memo=True,
        )

    def test_currency_validation_memo_account_guard_and_decimal_precision(self):
        self.client.force_authenticate(user=self.admin)

        # Initially missing Base Currency in readiness check
        init_get = self.client.get(f"/api/v1/bua/business-units/{self.bu.id}/setup/")
        self.assertIn("Value 1 (Base Currency) code is mandatory.", init_get.data["currency_readiness_issues"])

        # Base currency JPY (0 dp) cannot be configured with 2 decimal places
        r_jpy = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {"value1": {"v1_currency_code": "JPY", "v1_decimal_places": 2}},
            format="json",
        )
        self.assertEqual(r_jpy.status_code, 400)

        # Automatic balancing rejects Memo account
        r_memo = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "value1": {
                    "v1_currency_code": "USD",
                    "v1_decimal_places": 2,
                    "v1_balancing_mode": "AUTOMATIC",
                    "v1_rounding_threshold": "0.0500",
                    "v1_credit_account_code": "MEMO1",
                    "v1_debit_account_code": "9902",
                }
            },
            format="json",
        )
        self.assertEqual(r_memo.status_code, 400)

        # Reporting Currency Value 3 cannot use Automatic balancing or be Pivot=3
        r_rep = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "general_entries": {"pivot_currency": 1},
                "value1": {"v1_currency_code": "USD", "v1_decimal_places": 2},
                "value3": {
                    "v3_value_type": "REPORTING",
                    "v3_currency_code": "EUR",
                    "v3_post_rule": "ALWAYS_CALCULATED",
                    "v3_balancing_mode": "AUTOMATIC",
                    "v3_rounding_threshold": "0.0500",
                    "v3_credit_account_code": "9901",
                    "v3_debit_account_code": "9902",
                },
            },
            format="json",
        )
        self.assertEqual(r_rep.status_code, 400)

        # Valid configuration: V1=USD (Auto), V2=Calculated If Not Entered, V3=EUR (Second Base, Auto)
        r_ok = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "general_entries": {"pivot_currency": 1},
                "value1": {
                    "v1_currency_code": "USD",
                    "v1_post_rule": "MUST_ENTER",
                    "v1_decimal_places": 2,
                    "v1_balancing_mode": "AUTOMATIC",
                    "v1_rounding_threshold": "0.0500",
                    "v1_credit_account_code": "9901",
                    "v1_debit_account_code": "9902",
                },
                "value2": {
                    "v2_post_rule": "CALCULATED_IF_NOT_ENTERED",
                    "v2_balancing_mode": "MANUAL",
                    "v2_credit_account_code": "9901",
                    "v2_debit_account_code": "9902",
                },
                "value3": {
                    "v3_value_type": "SECOND_BASE",
                    "v3_currency_code": "EUR",
                    "v3_post_rule": "ALWAYS_CALCULATED",
                    "v3_decimal_places": 2,
                    "v3_balancing_mode": "AUTOMATIC",
                    "v3_rounding_threshold": "0.0500",
                    "v3_credit_account_code": "9901",
                    "v3_debit_account_code": "9902",
                },
            },
            format="json",
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.data)
        self.assertEqual(r_ok.data["currency_readiness_issues"], [])

        # Posted transaction safeguard: cannot change Base Currency or reduce decimal places
        self.bu.has_posted_transactions = True
        self.bu.save(update_fields=["has_posted_transactions"])
        r_chg_v1 = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {"value1": {"v1_currency_code": "EUR"}},
            format="json",
        )
        self.assertEqual(r_chg_v1.status_code, 409)

    def test_currency_posting_rules_rate_lookup_and_1_to_1_self_rate(self):
        from decimal import Decimal
        from bua.services_currency import lookup_exchange_rate

        # Fixed self-conversion is always 1:1
        self.assertEqual(lookup_exchange_rate(self.domain, "EUR", "EUR"), Decimal("1.00000000"))

        self.client.force_authenticate(user=self.admin)
        # Configure: Pivot=1 (USD), V2=CALCULATED_IF_NOT_ENTERED, V3=SECOND_BASE (EUR)
        self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "general_entries": {"pivot_currency": 1},
                "value1": {"v1_currency_code": "USD", "v1_post_rule": "MUST_ENTER", "v1_decimal_places": 2},
                "value2": {"v2_post_rule": "CALCULATED_IF_NOT_ENTERED", "v2_balancing_mode": "NONE"},
                "value3": {
                    "v3_value_type": "SECOND_BASE",
                    "v3_currency_code": "EUR",
                    "v3_post_rule": "ALWAYS_CALCULATED",
                    "v3_decimal_places": 2,
                },
            },
            format="json",
        )

        # With v2_currency_code=KES, calculates V2 (130.00 * 100 = 13000.00) and V3 (0.92 * 100 = 92.00)
        r_calc = self.client.post(
            "/api/v1/bua/currencies/calculate-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "v1_amount": "100.00",
                "v2_currency_code": "KES",
                "tx_date": "2026-03-05",
                "fiscal_year": 2026,
                "period_number": 1,
            },
            format="json",
        )
        self.assertEqual(r_calc.status_code, 200, r_calc.data)
        self.assertEqual(r_calc.data["v2_amount"], "13000.00")
        self.assertEqual(r_calc.data["v3_amount"], "92.00")

        # When v2_currency_code omitted under CALCULATED_IF_NOT_ENTERED, falls back to Base (USD, 100.00)
        r_fallback = self.client.post(
            "/api/v1/bua/currencies/calculate-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "v1_amount": "100.00",
                "fiscal_year": 2026,
                "period_number": 1,
            },
            format="json",
        )
        self.assertEqual(r_fallback.status_code, 200, r_fallback.data)
        self.assertEqual(r_fallback.data["v2_currency_code"], "USD")
        self.assertEqual(r_fallback.data["v2_amount"], "100.00")

        # When V2=UNDEFINED, supplying V2 amount/currency is rejected
        self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {"value2": {"v2_post_rule": "UNDEFINED"}},
            format="json",
        )
        r_undef = self.client.post(
            "/api/v1/bua/currencies/calculate-preview/",
            {"business_unit_id": str(self.bu.id), "v1_amount": "100.00", "v2_currency_code": "KES"},
            format="json",
        )
        self.assertEqual(r_undef.status_code, 400)

    def test_automatic_journal_balancing_and_rounding_safeguards(self):
        self.client.force_authenticate(user=self.admin)

        # Pivot = Value 1 (Base), V1 = USD (Auto 0.05), V3 = EUR (Second Base Auto 0.05)
        r_cfg = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "general_entries": {"pivot_currency": 1},
                "value1": {
                    "v1_currency_code": "USD",
                    "v1_post_rule": "MUST_ENTER",
                    "v1_decimal_places": 2,
                    "v1_balancing_mode": "AUTOMATIC",
                    "v1_rounding_threshold": "0.0500",
                    "v1_credit_account_code": "9901",
                    "v1_debit_account_code": "9902",
                },
                "value2": {
                    "v2_post_rule": "ONLY_IF_ENTERED",
                    "v2_balancing_mode": "MANUAL",
                    "v2_credit_account_code": "9901",
                    "v2_debit_account_code": "9902",
                },
                "value3": {
                    "v3_value_type": "SECOND_BASE",
                    "v3_currency_code": "EUR",
                    "v3_post_rule": "ALWAYS_CALCULATED",
                    "v3_decimal_places": 2,
                    "v3_balancing_mode": "AUTOMATIC",
                    "v3_rounding_threshold": "0.0500",
                    "v3_credit_account_code": "9901",
                    "v3_debit_account_code": "9902",
                },
            },
            format="json",
        )
        self.assertEqual(r_cfg.status_code, 200, r_cfg.data)

        # 1. Qualifying rounding difference (+0.02 in V1, -0.01 in V3, while V2 balances to 0.00)
        r_qualify = self.client.post(
            "/api/v1/bua/currencies/balance-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "lines": [
                    {"account_code": "1000", "v1_amount": "100.02", "v2_amount": "13000.00", "v2_currency_code": "KES", "v3_amount": "92.00"},
                    {"account_code": "2000", "v1_amount": "-100.00", "v2_amount": "-13000.00", "v2_currency_code": "KES", "v3_amount": "-92.01"},
                ],
            },
            format="json",
        )
        self.assertEqual(r_qualify.status_code, 200, r_qualify.data)
        self.assertTrue(r_qualify.data["balanced"])
        self.assertEqual(r_qualify.data["final_totals"], {"v1": "0.00", "v2": "0.00", "v3": "0.00"})
        gen = r_qualify.data["generated_rounding_lines"]
        self.assertEqual(len(gen), 2)
        self.assertEqual(gen[0]["account_code"], "9901")  # Credit balancing for positive excess +0.02
        self.assertEqual(gen[0]["v1_amount"], "-0.02")
        self.assertEqual(gen[1]["account_code"], "9902")  # Debit balancing for negative excess -0.01
        self.assertEqual(gen[1]["v3_amount"], "0.01")

        # 2. Exceeds threshold (0.10 > 0.05) -> rejected
        r_exceed = self.client.post(
            "/api/v1/bua/currencies/balance-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "lines": [
                    {"account_code": "1000", "v1_amount": "100.10", "v2_amount": "13000.00", "v2_currency_code": "KES", "v3_amount": "92.00"},
                    {"account_code": "2000", "v1_amount": "-100.00", "v2_amount": "-13000.00", "v2_currency_code": "KES", "v3_amount": "-92.00"},
                ],
            },
            format="json",
        )
        self.assertEqual(r_exceed.status_code, 400)

        # 3. Other currency (V2) out of balance -> rejected (must NOT auto-balance V1)
        r_other_unbal = self.client.post(
            "/api/v1/bua/currencies/balance-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "lines": [
                    {"account_code": "1000", "v1_amount": "100.01", "v2_amount": "13050.00", "v2_currency_code": "KES", "v3_amount": "92.00"},
                    {"account_code": "2000", "v1_amount": "-100.00", "v2_amount": "-13000.00", "v2_currency_code": "KES", "v3_amount": "-92.00"},
                ],
            },
            format="json",
        )
        self.assertEqual(r_other_unbal.status_code, 400)

        # 4. Single-line journal -> rejected (not attributable to conversion rounding)
        r_single = self.client.post(
            "/api/v1/bua/currencies/balance-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "lines": [
                    {"account_code": "1000", "v1_amount": "0.02", "v2_amount": "0.00", "v2_currency_code": "KES", "v3_amount": "0.00"},
                ],
            },
            format="json",
        )
        self.assertEqual(r_single.status_code, 400)


class BUAPhase5Tests(TestCase):
    """Tests for Phase 5: Optional Values 4 and 5, and Memo Value configuration & engine."""

    def setUp(self):
        from datetime import date
        from decimal import Decimal
        from bua.models import (
            AccountReference,
            AccountTypeChoice,
            CurrencyCode,
            CurrencyDailyRate,
            CurrencyPeriodRate,
        )

        self.client = APIClient()
        self.org = ClientOrganization.objects.create(
            name="Acme Corp", code="acme", contact_email="ops@acme.test"
        )
        self.domain = get_or_create_domain_for_organization(self.org)
        self.admin = User.objects.create_user(
            email="admin5@acme.test",
            password="secret-pass-123",
            first_name="Ada",
            last_name="Admin",
            role=Role.ADMIN,
            organization=self.org,
        )
        self.live_grp = BusinessUnitGroup.objects.create(
            domain=self.domain,
            code="LIVE-1",
            name="Live Group",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.bu = BusinessUnit.objects.create(
            domain=self.domain,
            group=self.live_grp,
            code="FIN",
            name="Finance HQ",
            connection_status=ConnectionStatus.ONLINE,
        )
        CurrencyCode.objects.create(domain=self.domain, code="USD", name="US Dollar", decimal_places=2)
        CurrencyCode.objects.create(domain=self.domain, code="EUR", name="Euro", decimal_places=2)
        CurrencyCode.objects.create(domain=self.domain, code="GBP", name="British Pound", decimal_places=2)
        CurrencyPeriodRate.objects.create(
            domain=self.domain,
            from_currency="USD",
            to_currency="EUR",
            fiscal_year=2026,
            period_number=1,
            rate=Decimal("0.92000000"),
        )
        CurrencyDailyRate.objects.create(
            domain=self.domain,
            from_currency="USD",
            to_currency="GBP",
            effective_date=date(2026, 3, 1),
            rate=Decimal("0.79000000"),
        )
        AccountReference.objects.create(
            domain=self.domain,
            business_unit=self.bu,
            account_code="9901",
            name="Rounding Gain",
            account_type=AccountTypeChoice.REVENUE,
        )
        AccountReference.objects.create(
            domain=self.domain,
            business_unit=self.bu,
            account_code="9902",
            name="Rounding Loss",
            account_type=AccountTypeChoice.EXPENSE,
        )
        AccountReference.objects.create(
            domain=self.domain,
            business_unit=self.bu,
            account_code="MEMO1",
            name="Statistical Hours",
            account_type=AccountTypeChoice.MEMO,
            is_memo=True,
        )

    def test_optional_defaults_pivot_exclusion_posted_guards_and_copy(self):
        self.client.force_authenticate(user=self.admin)

        # Disabled by default
        init_setup = self.client.get(f"/api/v1/bua/business-units/{self.bu.id}/setup/")
        self.assertEqual(init_setup.status_code, 200)
        self.assertFalse(init_setup.data["value4"]["v4_enabled"])
        self.assertFalse(init_setup.data["value5"]["v5_enabled"])
        self.assertFalse(init_setup.data["memo"]["memo_enabled"])

        # Values 4 and 5 cannot be selected as Pivot Currency
        for bad_pivot in (4, 5):
            r_piv = self.client.patch(
                f"/api/v1/bua/business-units/{self.bu.id}/setup/",
                {"general_entries": {"pivot_currency": bad_pivot}},
                format="json",
            )
            self.assertEqual(r_piv.status_code, 400)

        # Configure V1 + optional V4 (Fixed EUR), V5 (Rate-only GBP), Memo (Hours)
        r_save = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "value1": {"v1_currency_code": "USD", "v1_decimal_places": 2},
                "value4": {
                    "v4_enabled": True,
                    "v4_currency_mode": "FIXED",
                    "v4_currency_code": "EUR",
                    "v4_post_rule": "ALWAYS_CALCULATED",
                    "v4_decimal_places": 2,
                    "v4_balancing_mode": "AUTOMATIC",
                    "v4_rounding_threshold": "0.0500",
                    "v4_credit_account_code": "9901",
                    "v4_debit_account_code": "9902",
                },
                "value5": {
                    "v5_enabled": True,
                    "v5_currency_code": "GBP",
                    "v5_rate_source_value": 1,
                    "v5_post_rule": "RATE_ONLY",
                },
                "memo": {
                    "memo_enabled": True,
                    "memo_name": "Billable Hours",
                    "memo_unit_label": "Hours",
                    "memo_post_rule": "OPTIONAL",
                    "memo_decimal_places": 2,
                },
            },
            format="json",
        )
        self.assertEqual(r_save.status_code, 200, r_save.data)
        self.assertEqual(r_save.data["currency_readiness_issues"], [])

        # Copy configuration preserves V4/V5/Memo settings
        r_copy = self.client.post(
            "/api/v1/bua/business-units/copy/",
            {
                "source_business_unit_id": str(self.bu.id),
                "destination_group_id": str(self.live_grp.id),
                "new_code": "CP5",
                "new_name": "Phase 5 Copy",
                "copy_configuration": True,
                "copy_transaction_data": False,
            },
            format="json",
        )
        self.assertEqual(r_copy.status_code, 201, r_copy.data)
        copy_setup = self.client.get(f"/api/v1/bua/business-units/{r_copy.data['id']}/setup/")
        self.assertTrue(copy_setup.data["value4"]["v4_enabled"])
        self.assertEqual(copy_setup.data["value4"]["v4_currency_code"], "EUR")
        self.assertTrue(copy_setup.data["value5"]["v5_enabled"])
        self.assertEqual(copy_setup.data["value5"]["v5_currency_code"], "GBP")
        self.assertTrue(copy_setup.data["memo"]["memo_enabled"])
        self.assertEqual(copy_setup.data["memo"]["memo_unit_label"], "Hours")

        # Posted transaction immutability guards
        self.bu.has_posted_transactions = True
        self.bu.save(update_fields=["has_posted_transactions"])
        for payload in (
            {"value4": {"v4_enabled": False, "v4_currency_mode": "NOT_DEFINED", "v4_currency_code": "", "v4_post_rule": "UNDEFINED", "v4_balancing_mode": "NONE"}},
            {"value4": {"v4_currency_mode": "VARIABLE", "v4_currency_code": "", "v4_post_rule": "ONLY_IF_ENTERED", "v4_balancing_mode": "MANUAL"}},
            {"value4": {"v4_decimal_places": 1}},
            {"value5": {"v5_enabled": False, "v5_post_rule": "UNDEFINED"}},
            {"value5": {"v5_currency_code": "EUR"}},
            {"memo": {"memo_enabled": False, "memo_post_rule": "UNDEFINED"}},
            {"memo": {"memo_decimal_places": 0}},
        ):
            resp = self.client.patch(
                f"/api/v1/bua/business-units/{self.bu.id}/setup/",
                payload,
                format="json",
            )
            self.assertEqual(resp.status_code, 409, f"Expected 409 for {payload}, got {resp.data}")

    def test_value4_fixed_and_variable_set_balancing_rules(self):
        self.client.force_authenticate(user=self.admin)

        # Variable V4 rejects AUTOMATIC balancing, ALWAYS_CALCULATED, and fixed code
        for bad_v4 in (
            {"v4_enabled": True, "v4_currency_mode": "VARIABLE", "v4_post_rule": "ONLY_IF_ENTERED", "v4_balancing_mode": "AUTOMATIC", "v4_rounding_threshold": "0.0500", "v4_credit_account_code": "9901", "v4_debit_account_code": "9902"},
            {"v4_enabled": True, "v4_currency_mode": "VARIABLE", "v4_post_rule": "ALWAYS_CALCULATED", "v4_balancing_mode": "NONE"},
            {"v4_enabled": True, "v4_currency_mode": "VARIABLE", "v4_currency_code": "EUR", "v4_post_rule": "ONLY_IF_ENTERED", "v4_balancing_mode": "NONE"},
            {"v4_enabled": True, "v4_currency_mode": "VARIABLE", "v4_post_rule": "ONLY_IF_ENTERED", "v4_balancing_mode": "MANUAL", "v4_credit_account_code": "MEMO1", "v4_debit_account_code": "9902"},
        ):
            r_bad = self.client.patch(
                f"/api/v1/bua/business-units/{self.bu.id}/setup/",
                {"value1": {"v1_currency_code": "USD"}, "value4": bad_v4},
                format="json",
            )
            self.assertEqual(r_bad.status_code, 400, f"Expected 400 for {bad_v4}, got {r_bad.data}")

        # Configure Variable V4 with Manual balancing
        r_var = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "value1": {"v1_currency_code": "USD"},
                "value2": {"v2_post_rule": "UNDEFINED"},
                "value4": {
                    "v4_enabled": True,
                    "v4_currency_mode": "VARIABLE",
                    "v4_currency_code": "",
                    "v4_post_rule": "ONLY_IF_ENTERED",
                    "v4_balancing_mode": "MANUAL",
                    "v4_credit_account_code": "9901",
                    "v4_debit_account_code": "9902",
                },
            },
            format="json",
        )
        self.assertEqual(r_var.status_code, 200, r_var.data)

        r_unbal = self.client.post(
            "/api/v1/bua/currencies/balance-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "lines": [
                    {"account_code": "1000", "v1_amount": "100.00", "v4_amount": "80.00", "v4_currency_code": "GBP"},
                    {"account_code": "2000", "v1_amount": "-100.00", "v4_amount": "-75.00", "v4_currency_code": "GBP"},
                ],
            },
            format="json",
        )
        self.assertEqual(r_unbal.status_code, 400)

        # Switch V4 to FIXED (EUR) with AUTOMATIC rounding balancing
        r_fix = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "value1": {"v1_currency_code": "USD", "v1_balancing_mode": "MANUAL"},
                "value4": {
                    "v4_enabled": True,
                    "v4_currency_mode": "FIXED",
                    "v4_currency_code": "EUR",
                    "v4_post_rule": "ALWAYS_CALCULATED",
                    "v4_decimal_places": 2,
                    "v4_balancing_mode": "AUTOMATIC",
                    "v4_rounding_threshold": "0.0500",
                    "v4_credit_account_code": "9901",
                    "v4_debit_account_code": "9902",
                },
            },
            format="json",
        )
        self.assertEqual(r_fix.status_code, 200, r_fix.data)

        r_calc = self.client.post(
            "/api/v1/bua/currencies/calculate-preview/",
            {"business_unit_id": str(self.bu.id), "v1_amount": "100.00", "tx_date": "2026-03-05"},
            format="json",
        )
        self.assertEqual(r_calc.status_code, 200, r_calc.data)
        self.assertEqual(r_calc.data["v4_currency_code"], "EUR")
        self.assertEqual(r_calc.data["v4_amount"], "92.00")

        r_bal = self.client.post(
            "/api/v1/bua/currencies/balance-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "lines": [
                    {"account_code": "1000", "v1_amount": "100.00", "v4_amount": "92.02"},
                    {"account_code": "2000", "v1_amount": "-100.00", "v4_amount": "-92.00"},
                ],
            },
            format="json",
        )
        self.assertEqual(r_bal.status_code, 200, r_bal.data)
        self.assertEqual(r_bal.data["final_totals"]["v4"], "0.00")
        self.assertEqual(len(r_bal.data["generated_rounding_lines"]), 1)
        self.assertEqual(r_bal.data["generated_rounding_lines"][0]["balancing_slot"], "Value 4")
        self.assertEqual(r_bal.data["generated_rounding_lines"][0]["v4_amount"], "-0.02")

    def test_value5_rate_only_and_memo_sign_preservation(self):
        self.client.force_authenticate(user=self.admin)

        # Value 5 cannot reference Value 3 while Value 3 is Not Defined
        r_bad_v5 = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "value1": {"v1_currency_code": "USD"},
                "value5": {"v5_enabled": True, "v5_currency_code": "GBP", "v5_rate_source_value": 3, "v5_post_rule": "RATE_ONLY"},
            },
            format="json",
        )
        self.assertEqual(r_bad_v5.status_code, 400)

        # Configure V5 (GBP, rate from V1 USD) & Memo (Required on Memo Accounts)
        r_cfg = self.client.patch(
            f"/api/v1/bua/business-units/{self.bu.id}/setup/",
            {
                "value1": {"v1_currency_code": "USD"},
                "value2": {"v2_post_rule": "UNDEFINED"},
                "value5": {"v5_enabled": True, "v5_currency_code": "GBP", "v5_rate_source_value": 1, "v5_post_rule": "RATE_ONLY"},
                "memo": {
                    "memo_enabled": True,
                    "memo_name": "Statistical Hours",
                    "memo_unit_label": "Hours",
                    "memo_post_rule": "REQUIRED_FOR_MEMO_ACCOUNTS",
                    "memo_decimal_places": 2,
                },
            },
            format="json",
        )
        self.assertEqual(r_cfg.status_code, 200, r_cfg.data)

        # Value 5 rejects transaction amounts in both calculate-preview and balance-preview
        r_v5_amt = self.client.post(
            "/api/v1/bua/currencies/calculate-preview/",
            {"business_unit_id": str(self.bu.id), "v1_amount": "100.00", "v5_amount": "79.00"},
            format="json",
        )
        self.assertEqual(r_v5_amt.status_code, 400)

        r_v5_bal_amt = self.client.post(
            "/api/v1/bua/currencies/balance-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "lines": [
                    {"account_code": "1000", "v1_amount": "100.00", "v5_amount": "79.00"},
                    {"account_code": "2000", "v1_amount": "-100.00"},
                ],
            },
            format="json",
        )
        self.assertEqual(r_v5_bal_amt.status_code, 400)

        # Value 5 returns reference rate only (v5_amount=None), and Memo enforces MEMO1 + preserves debit/credit sign
        r_req_memo = self.client.post(
            "/api/v1/bua/currencies/calculate-preview/",
            {"business_unit_id": str(self.bu.id), "v1_amount": "100.00", "account_code": "MEMO1"},
            format="json",
        )
        self.assertEqual(r_req_memo.status_code, 400)

        r_dr = self.client.post(
            "/api/v1/bua/currencies/calculate-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "v1_amount": "100.00",
                "memo_amount": "12.5",
                "account_code": "MEMO1",
                "debit_credit": "D",
                "tx_date": "2026-03-05",
            },
            format="json",
        )
        self.assertEqual(r_dr.status_code, 200, r_dr.data)
        self.assertEqual(r_dr.data["v5_currency_code"], "GBP")
        self.assertEqual(r_dr.data["v5_reference_rate"], "0.79000000")
        self.assertIsNone(r_dr.data["v5_amount"])
        self.assertEqual(r_dr.data["memo_amount"], "12.50")
        self.assertEqual(r_dr.data["memo_unit_label"], "Hours")

        r_cr = self.client.post(
            "/api/v1/bua/currencies/calculate-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "v1_amount": "-100.00",
                "memo_amount": "4.25",
                "debit_credit": "C",
                "tx_date": "2026-03-05",
            },
            format="json",
        )
        self.assertEqual(r_cr.status_code, 200, r_cr.data)
        self.assertEqual(r_cr.data["memo_amount"], "-4.25")

        # Statistical Memo totals preserve net sign and do not fail balancing checks
        r_memo_bal = self.client.post(
            "/api/v1/bua/currencies/balance-preview/",
            {
                "business_unit_id": str(self.bu.id),
                "lines": [
                    {"account_code": "MEMO1", "v1_amount": "100.00", "memo_amount": "12.50"},
                    {"account_code": "2000", "v1_amount": "-100.00", "memo_amount": "-4.25"},
                ],
            },
            format="json",
        )
        self.assertEqual(r_memo_bal.status_code, 200, r_memo_bal.data)
        self.assertTrue(r_memo_bal.data["balanced"])
        self.assertEqual(r_memo_bal.data["final_totals"]["memo"], "8.25")


class BUAPhase6Tests(TestCase):
    """Tests for Phase 6: Tab 9 Data Access Groups, Direct Grants, Locks, SSC, and Module Guard."""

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
            email="platform6@flaxem.test",
            password="secret-pass-123",
            first_name="Plat",
            last_name="Admin",
            role=Role.PLATFORM_ADMIN,
        )
        self.admin_a = User.objects.create_user(
            email="admin6@acme.test",
            password="secret-pass-123",
            first_name="Ada",
            last_name="Admin",
            role=Role.ADMIN,
            organization=self.org_a,
        )
        self.finance_a = User.objects.create_user(
            email="fin6@acme.test",
            password="secret-pass-123",
            first_name="Fin",
            last_name="User",
            role=Role.FINANCIAL_USER,
            organization=self.org_a,
        )
        self.auditor_a = User.objects.create_user(
            email="aud6@acme.test",
            password="secret-pass-123",
            first_name="Aud",
            last_name="Itor",
            role=Role.AUDITOR,
            organization=self.org_a,
        )
        self.finance_b = User.objects.create_user(
            email="fin6@beta.test",
            password="secret-pass-123",
            first_name="Beta",
            last_name="User",
            role=Role.FINANCIAL_USER,
            organization=self.org_b,
        )

        self.live_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="LIVE-1",
            name="Live Group",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )
        self.store_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="STORE-1",
            name="Store Group",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )
        self.bu_live = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="FIN",
            name="Finance Live",
            connection_status=ConnectionStatus.ONLINE,
            setup_status=SetupStatus.READY,
        )
        self.bu_draft = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="DRF",
            name="Draft Live",
            connection_status=ConnectionStatus.ONLINE,
            setup_status=SetupStatus.DRAFT,
        )
        self.bu_offline = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_grp,
            code="OFF",
            name="Offline Live",
            connection_status=ConnectionStatus.OFFLINE,
            setup_status=SetupStatus.READY,
        )
        self.bu_store = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.store_grp,
            code="FIN",
            name="Finance Store",
            connection_status=ConnectionStatus.OFFLINE,
            setup_status=SetupStatus.READY,
        )

    def test_data_access_group_membership_tenant_isolation_and_direct_grants(self):
        # Non-admin cannot create DAG
        self.client.force_authenticate(user=self.finance_a)
        r_forb = self.client.post(
            "/api/v1/bua/data-access-groups/",
            {"code": "DAG-NO", "name": "Forbidden"},
            format="json",
        )
        self.assertEqual(r_forb.status_code, 403)

        # Admin creates DAG, assigns to bu_live, adds finance_a
        self.client.force_authenticate(user=self.admin_a)
        r_dag = self.client.post(
            "/api/v1/bua/data-access-groups/",
            {"code": "DAG-FIN", "name": "Finance Operators", "description": "Core finance team"},
            format="json",
        )
        self.assertEqual(r_dag.status_code, 201, r_dag.data)
        dag_id = r_dag.data["id"]

        r_assign = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/access/",
            {"data_access_group_id": dag_id},
            format="json",
        )
        self.assertEqual(r_assign.status_code, 200, r_assign.data)
        self.assertEqual(r_assign.data["assigned_data_access_group_code"], "DAG-FIN")

        # Cross-organization user rejected from DAG membership & direct BU grant
        r_cross_dag = self.client.post(
            f"/api/v1/bua/data-access-groups/{dag_id}/members/",
            {"user_id": str(self.finance_b.id)},
            format="json",
        )
        self.assertEqual(r_cross_dag.status_code, 400)

        r_cross_bu = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/access/",
            {"user_id": str(self.finance_b.id)},
            format="json",
        )
        self.assertEqual(r_cross_bu.status_code, 400)

        # Add finance_a to DAG and verify setup payload includes data_access context
        r_mem = self.client.post(
            f"/api/v1/bua/data-access-groups/{dag_id}/members/",
            {"user_id": str(self.finance_a.id)},
            format="json",
        )
        self.assertEqual(r_mem.status_code, 201, r_mem.data)
        self.assertEqual(len(r_mem.data["members"]), 1)

        # Direct grant for auditor forces read_only=True even if read_only=False requested
        r_aud = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/access/",
            {"user_id": str(self.auditor_a.id), "read_only": False},
            format="json",
        )
        self.assertEqual(r_aud.status_code, 200, r_aud.data)
        aud_grant = next(g for g in r_aud.data["direct_user_grants"] if g["user_id"] == str(self.auditor_a.id))
        self.assertTrue(aud_grant["read_only"])

        r_setup = self.client.get(f"/api/v1/bua/business-units/{self.bu_live.id}/setup/")
        self.assertEqual(r_setup.status_code, 200)
        self.assertEqual(r_setup.data["data_access"]["assigned_data_access_group_code"], "DAG-FIN")

        # Revoke membership & direct grant
        self.assertEqual(
            self.client.delete(f"/api/v1/bua/data-access-groups/{dag_id}/members/{self.finance_a.id}/").status_code,
            200,
        )
        self.assertEqual(
            self.client.delete(f"/api/v1/bua/business-units/{self.bu_live.id}/access/users/{self.auditor_a.id}/").status_code,
            200,
        )
        for code in ("CREATE_DAG", "GRANT_DAG_MEMBER", "GRANT_BU_ACCESS", "REVOKE_DAG_MEMBER", "REVOKE_BU_ACCESS"):
            self.assertTrue(BUAAuditLog.objects.filter(domain=self.domain_a, action_code=code).exists())

    def test_operational_module_guard_live_online_ready_store_and_locks(self):
        dag = DataAccessGroup.objects.create(domain=self.domain_a, code="DAG-OPS", name="Ops Access")
        self.bu_live.data_access_group = dag
        self.bu_live.save()

        # Unassigned finance_a is blocked from bu_live
        self.client.force_authenticate(user=self.finance_a)
        r_denied = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/access/check/",
            {"write": True, "enforce": True, "module_name": "GL"},
            format="json",
        )
        self.assertEqual(r_denied.status_code, 403)

        # Grant DAG membership -> finance_a gets GL write access on LIVE+ONLINE+READY bu_live
        DataAccessGroupMember.objects.create(data_access_group=dag, user=self.finance_a)
        r_ok = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/access/check/",
            {"write": True, "enforce": True, "module_name": "GL"},
            format="json",
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.data)
        self.assertTrue(r_ok.data["allowed"])

        # Auditor with direct grant gets read=True, write=False (403 on enforce write)
        BusinessUnitUserAccess.objects.create(business_unit=self.bu_live, user=self.auditor_a, read_only=True)
        self.client.force_authenticate(user=self.auditor_a)
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/business-units/{self.bu_live.id}/access/check/",
                {"write": False, "enforce": True},
                format="json",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/business-units/{self.bu_live.id}/access/check/",
                {"write": True, "enforce": True},
                format="json",
            ).status_code,
            403,
        )

        # Store, Draft, and Offline BUs are strictly blocked from operational ERP modules even for DAG/direct grants
        self.client.force_authenticate(user=self.finance_a)
        for blocked_bu in (self.bu_store, self.bu_draft, self.bu_offline):
            BusinessUnitUserAccess.objects.create(business_unit=blocked_bu, user=self.finance_a, read_only=False)
            r_blk = self.client.post(
                f"/api/v1/bua/business-units/{blocked_bu.id}/access/check/",
                {"write": True, "enforce": True},
                format="json",
            )
            self.assertEqual(r_blk.status_code, 403, f"Expected 403 for {blocked_bu.code}, got {r_blk.data}")

        # Admin acquires exclusive BACKUP lock -> concurrent ARCHIVE lock & GL module entry return 409 Conflict
        self.client.force_authenticate(user=self.admin_a)
        r_lock = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/locks/",
            {"operation_type": "BACKUP", "notes": "Nightly backup"},
            format="json",
        )
        self.assertEqual(r_lock.status_code, 201, r_lock.data)
        lock_id = r_lock.data["id"]

        r_lock_dup = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/locks/",
            {"operation_type": "ARCHIVE"},
            format="json",
        )
        self.assertEqual(r_lock_dup.status_code, 409)

        self.client.force_authenticate(user=self.finance_a)
        r_locked_mod = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/access/check/",
            {"write": True, "enforce": True},
            format="json",
        )
        self.assertEqual(r_locked_mod.status_code, 409)

        # Release lock -> operational access resumes
        self.client.force_authenticate(user=self.admin_a)
        r_rel = self.client.post(f"/api/v1/bua/locks/{lock_id}/release/", {}, format="json")
        self.assertEqual(r_rel.status_code, 200)

        self.client.force_authenticate(user=self.finance_a)
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/business-units/{self.bu_live.id}/access/check/",
                {"write": True, "enforce": True},
                format="json",
            ).status_code,
            200,
        )

    def test_ssc_configuration_connectivity_separation_and_cross_org_module_audit(self):
        # Enabling SSC configuration leaves runtime connectivity as CONFIGURED_DISCONNECTED
        self.client.force_authenticate(user=self.admin_a)
        r_cfg = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/ssc/",
            {"action": "configure", "ssc_active": True},
            format="json",
        )
        self.assertEqual(r_cfg.status_code, 200, r_cfg.data)
        self.assertTrue(r_cfg.data["ssc_active"])
        self.assertEqual(r_cfg.data["ssc_connectivity_status"], "CONFIGURED_DISCONNECTED")

        # Connectivity check on ONLINE BU verifies CONNECTED; on OFFLINE BU reports ERROR
        r_chk_ok = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/ssc/",
            {"action": "check"},
            format="json",
        )
        self.assertEqual(r_chk_ok.status_code, 200)
        self.assertEqual(r_chk_ok.data["ssc_connectivity_status"], "CONNECTED")

        self.client.post(
            f"/api/v1/bua/business-units/{self.bu_offline.id}/ssc/",
            {"action": "configure", "ssc_active": True},
            format="json",
        )
        r_chk_err = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_offline.id}/ssc/",
            {"action": "check"},
            format="json",
        )
        self.assertEqual(r_chk_err.status_code, 200)
        self.assertEqual(r_chk_err.data["ssc_connectivity_status"], "ERROR")

        # Platform admin cross-org module check is audited
        self.client.force_authenticate(user=self.platform_admin)
        r_plat = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_live.id}/access/check/",
            {"write": True, "enforce": True, "module_name": "AP"},
            format="json",
        )
        self.assertEqual(r_plat.status_code, 200)
        self.assertTrue(
            BUAAuditLog.objects.filter(
                domain=self.domain_a,
                action_code="CROSS_ORG_MODULE_ACCESS",
                is_cross_organization=True,
            ).exists()
        )


