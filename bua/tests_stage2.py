"""
bua/tests_stage2.py

Automated integration tests for Phase 6 Extension — Stage 2:
  - Move Business Unit Between Groups (preconditions, limits, collisions, cross-tenant, Store isolation, audit)
  - Controlled Take Offline (Domain block, preflight inspection, Drain/Going Offline + warning, Force Disconnect,
    SSC disconnection adapter, Group per-BU results without false success)
  - Controlled Put Online (sync_required, Base Currency, parent Group Online, Store rejection, locks, Group batch)
  - Default Business Unit fallback & All-Groups-Offline UX context
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role
from bua.models import (
    BUAAuditLog,
    BUAOperationJob,
    BusinessUnit,
    BusinessUnitConfig,
    BusinessUnitGroup,
    BusinessUnitOperationLock,
    BusinessUnitUserAccess,
    ConnectionStatus,
    ConnectivityStatus,
    CurrencyCode,
    GroupType,
    MAX_BUSINESS_UNITS_PER_GROUP,
    OperationLockType,
    SetupStatus,
)
from bua.services import get_or_create_domain_for_organization
from licensing.models import ClientOrganization

User = get_user_model()


class BUAStage2MoveAndLifecycleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.org_a = ClientOrganization.objects.create(
            name="Acme Corp",
            code="ACME2",
            contact_email="admin@acme2.test",
        )
        self.org_b = ClientOrganization.objects.create(
            name="Beta Corp",
            code="BETA2",
            contact_email="admin@beta2.test",
        )
        self.domain_a = get_or_create_domain_for_organization(self.org_a)
        self.domain_b = get_or_create_domain_for_organization(self.org_b)

        self.admin_a = User.objects.create_user(
            email="admin2@acme.test",
            password="secret-pass-123",
            first_name="Alice",
            last_name="Admin",
            role=Role.ADMIN,
            organization=self.org_a,
        )
        self.finance_a = User.objects.create_user(
            email="fin2@acme.test",
            password="secret-pass-123",
            first_name="Fin",
            last_name="User",
            role=Role.FINANCIAL_USER,
            organization=self.org_a,
        )
        self.admin_b = User.objects.create_user(
            email="admin2@beta.test",
            password="secret-pass-123",
            first_name="Bob",
            last_name="Admin",
            role=Role.ADMIN,
            organization=self.org_b,
        )

        self.usd = CurrencyCode.objects.create(domain=self.domain_a, code="USD", name="US Dollar", decimal_places=2)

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
        self.store_1 = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="STORE-1",
            name="Archive Store",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )
        self.live_b = BusinessUnitGroup.objects.create(
            domain=self.domain_b,
            code="LIVE-B",
            name="Beta Live",
            group_type=GroupType.LIVE,
            connection_status=ConnectionStatus.ONLINE,
        )

        self.bu_fin = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_1,
            code="FIN",
            name="Finance Unit",
            connection_status=ConnectionStatus.ONLINE,
            setup_status=SetupStatus.READY,
            ssc_active=True,
            ssc_connectivity_status=ConnectivityStatus.CONNECTED,
            has_posted_transactions=True,
        )
        BusinessUnitConfig.objects.filter(business_unit=self.bu_fin).update(v1_currency_code="USD")

        self.bu_ops = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_1,
            code="OPS",
            name="Operations Unit",
            connection_status=ConnectionStatus.ONLINE,
            setup_status=SetupStatus.READY,
        )
        BusinessUnitConfig.objects.filter(business_unit=self.bu_ops).update(v1_currency_code="USD")

        self.bu_store = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.store_1,
            code="FIN",
            name="Store Copy of FIN",
            connection_status=ConnectionStatus.OFFLINE,
            setup_status=SetupStatus.READY,
        )
        BusinessUnitConfig.objects.filter(business_unit=self.bu_store).update(v1_currency_code="USD")

        BusinessUnitUserAccess.objects.create(business_unit=self.bu_fin, user=self.finance_a, read_only=False)
        BusinessUnitUserAccess.objects.create(business_unit=self.bu_ops, user=self.finance_a, read_only=False)

    def test_move_bu_preconditions_destination_validation_and_audit(self):
        self.client.force_authenticate(user=self.admin_a)

        # Online BU cannot be moved
        r_online = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_fin.id}/move/",
            {"destination_group_id": str(self.live_2.id)},
            format="json",
        )
        self.assertEqual(r_online.status_code, 409)

        # Connect an operator session, then take Offline only via force/drain -> active session blocks move
        self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {"session_key": "sess-1", "organization_id": str(self.org_a.id), "business_unit_id": str(self.bu_fin.id)},
            format="json",
        )
        self.bu_fin.connection_status = ConnectionStatus.OFFLINE
        self.bu_fin.save(update_fields=["connection_status"])

        r_val_sess = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_fin.id}/move/validate/",
            {"destination_group_id": str(self.live_2.id)},
            format="json",
        )
        self.assertEqual(r_val_sess.status_code, 200)
        self.assertFalse(r_val_sess.data["eligible"])
        self.assertTrue(any("active operator session" in x for x in r_val_sess.data["blocking_reasons"]))

        # Clear session, test sync_required blocking
        self.client.post(
            "/api/v1/bua/sessions/disconnect/",
            {"session_key": "sess-1", "organization_id": str(self.org_a.id), "business_unit_id": str(self.bu_fin.id)},
            format="json",
        )
        self.bu_fin.sync_required = True
        self.bu_fin.save(update_fields=["sync_required"])
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/business-units/{self.bu_fin.id}/move/",
                {"destination_group_id": str(self.live_2.id)},
                format="json",
            ).status_code,
            409,
        )
        self.bu_fin.sync_required = False
        self.bu_fin.save(update_fields=["sync_required"])

        # Cross-organization move blocked (403)
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/business-units/{self.bu_fin.id}/move/",
                {"destination_group_id": str(self.live_b.id)},
                format="json",
            ).status_code,
            403,
        )

        # Store BU mirroring FIN code cannot move to Live while FIN exists in Live
        r_dup_live = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_store.id}/move/validate/",
            {"destination_group_id": str(self.live_2.id)},
            format="json",
        )
        self.assertFalse(r_dup_live.data["eligible"])

        # Store destination shows warning cleanly
        r_store_warn = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_ops.id}/move/validate/",
            {"destination_group_id": str(self.store_1.id)},
            format="json",
        )
        self.assertTrue(any("Store group" in w for w in r_store_warn.data["warnings"]))

        # Successful move to live_2 keeps BU Offline, preserves identity & financial flag, writes audit + job
        r_move = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_fin.id}/move/",
            {"destination_group_id": str(self.live_2.id), "comment": "Relocate to LIVE-2"},
            format="json",
        )
        self.assertEqual(r_move.status_code, 200, r_move.data)
        self.bu_fin.refresh_from_db()
        self.assertEqual(self.bu_fin.group_id, self.live_2.id)
        self.assertEqual(self.bu_fin.connection_status, ConnectionStatus.OFFLINE)
        self.assertTrue(self.bu_fin.has_posted_transactions)
        self.assertEqual(self.bu_fin.last_action_code, "MOVED")

        audit = BUAAuditLog.objects.filter(entity_id=str(self.bu_fin.id), action_code="MOVED").first()
        self.assertIsNotNone(audit)
        self.assertEqual(audit.group_code_snapshot, "LIVE-1")
        self.assertEqual(audit.target_group_code, "LIVE-2")
        self.assertEqual(audit.post_action_status, ConnectionStatus.OFFLINE)
        self.assertTrue(BUAOperationJob.objects.filter(id=r_move.data["job"]["id"]).exists())

    def test_move_rejects_full_group_limit_100(self):
        self.client.force_authenticate(user=self.admin_a)
        full_grp = BusinessUnitGroup.objects.create(
            domain=self.domain_a,
            code="FULL-STORE",
            name="Full Store",
            group_type=GroupType.STORE,
            connection_status=ConnectionStatus.OFFLINE,
        )
        # Seed 100 units directly
        batch = []
        for idx in range(MAX_BUSINESS_UNITS_PER_GROUP):
            c = f"X{idx // 36 and chr(65 + (idx // 36)) or '0'}{chr(65 + (idx % 26))}"
            # Ensure deterministic unique 3-char codes A00..A99
            c = f"A{idx:02d}"
            batch.append(
                BusinessUnit(
                    domain=self.domain_a,
                    group=full_grp,
                    code=c,
                    name=f"Unit {c}",
                    is_live_environment=False,
                    connection_status=ConnectionStatus.OFFLINE,
                )
            )
        BusinessUnit.objects.bulk_create(batch)

        self.bu_ops.connection_status = ConnectionStatus.OFFLINE
        self.bu_ops.save(update_fields=["connection_status"])
        r_full = self.client.post(
            f"/api/v1/bua/business-units/{self.bu_ops.id}/move/",
            {"destination_group_id": str(full_grp.id)},
            format="json",
        )
        self.assertEqual(r_full.status_code, 409)

    def test_take_offline_domain_block_drain_force_ssc_and_group_partial(self):
        self.client.force_authenticate(user=self.admin_a)

        # Domain cannot be taken Offline
        r_dom = self.client.post(
            f"/api/v1/bua/entities/DOMAIN/{self.domain_a.id}/take-offline/",
            {},
            format="json",
        )
        self.assertEqual(r_dom.status_code, 400)

        # Already Offline single BU cannot be taken Offline again
        r_pre_off = self.client.get(
            f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_store.id}/disconnect-preflight/"
        )
        self.assertEqual(r_pre_off.status_code, 200)
        self.assertFalse(r_pre_off.data["can_take_offline"])
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_store.id}/take-offline/",
                {},
                format="json",
            ).status_code,
            409,
        )

        # Operator opens session on bu_fin -> preflight reflects operator & active SSC
        self.client.force_authenticate(user=self.finance_a)
        self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {"session_key": "tab-fin-1", "organization_id": str(self.org_a.id), "business_unit_id": str(self.bu_fin.id)},
            format="json",
        )

        self.client.force_authenticate(user=self.admin_a)
        r_pre = self.client.get(
            f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_fin.id}/disconnect-preflight/"
        )
        self.assertEqual(r_pre.status_code, 200)
        self.assertEqual(r_pre.data["active_operators_count"], 1)
        self.assertTrue(r_pre.data["integrations"][0]["will_suspend"])

        # Mode=drain puts BU into GOING_OFFLINE; existing user gets disconnection_warning; new tab blocked (423)
        r_drain = self.client.post(
            f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_fin.id}/take-offline/",
            {"mode": "drain", "comment": "Maintenance drain"},
            format="json",
        )
        self.assertEqual(r_drain.status_code, 200)
        self.assertEqual(r_drain.data["entity_status"], ConnectionStatus.GOING_OFFLINE)

        self.client.force_authenticate(user=self.finance_a)
        r_existing_hb = self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {"session_key": "tab-fin-1", "organization_id": str(self.org_a.id), "business_unit_id": str(self.bu_fin.id)},
            format="json",
        )
        self.assertEqual(r_existing_hb.status_code, 200)
        self.assertTrue(r_existing_hb.data["disconnection_warning"])

        r_new_hb = self.client.post(
            "/api/v1/bua/sessions/heartbeat/",
            {"session_key": "tab-fin-new", "organization_id": str(self.org_a.id), "business_unit_id": str(self.bu_fin.id)},
            format="json",
        )
        self.assertEqual(r_new_hb.status_code, 423)

        # Disconnecting active session completes GOING_OFFLINE -> OFFLINE and suspends SSC
        self.client.post(
            "/api/v1/bua/sessions/disconnect/",
            {"session_key": "tab-fin-1", "organization_id": str(self.org_a.id), "business_unit_id": str(self.bu_fin.id)},
            format="json",
        )
        self.bu_fin.refresh_from_db()
        self.assertEqual(self.bu_fin.connection_status, ConnectionStatus.OFFLINE)
        self.assertEqual(self.bu_fin.ssc_connectivity_status, ConnectivityStatus.CONFIGURED_DISCONNECTED)

        # Group-level Take Offline: lock bu_fin while leaving bu_ops unlocked -> reports honest partial failure
        self.client.force_authenticate(user=self.admin_a)
        self.bu_fin.connection_status = ConnectionStatus.ONLINE
        self.bu_fin.save(update_fields=["connection_status"])
        BusinessUnitOperationLock.objects.create(
            domain=self.domain_a,
            business_unit=self.bu_fin,
            operation_type=OperationLockType.BACKUP,
            locked_by=self.admin_a,
            expires_at=self.bu_fin.updated_at + __import__("datetime").timedelta(hours=1),
        )

        r_grp_off = self.client.post(
            f"/api/v1/bua/entities/GROUP/{self.live_1.id}/take-offline/",
            {"mode": "auto"},
            format="json",
        )
        self.assertEqual(r_grp_off.status_code, 200)
        self.assertEqual(r_grp_off.data["failed_count"], 1)
        self.assertEqual(r_grp_off.data["succeeded_count"], 1)
        self.live_1.refresh_from_db()
        self.assertNotEqual(self.live_1.connection_status, ConnectionStatus.OFFLINE)

    def test_put_online_preconditions_and_group_activation(self):
        self.client.force_authenticate(user=self.admin_a)

        # Store BU cannot be brought Online
        self.assertEqual(
            self.client.post(f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_store.id}/put-online/", {}, format="json").status_code,
            409,
        )

        # Sync required blocks Put Online
        self.bu_fin.connection_status = ConnectionStatus.OFFLINE
        self.bu_fin.sync_required = True
        self.bu_fin.save(update_fields=["connection_status", "sync_required"])
        r_sync_blk = self.client.post(
            f"/api/v1/bua/entities/BUSINESS_UNIT/{self.bu_fin.id}/put-online/",
            {},
            format="json",
        )
        self.assertEqual(r_sync_blk.status_code, 409)
        self.assertIn("Synchronization", r_sync_blk.data["detail"])

        # Unconfigured Base Currency blocks Put Online
        bu_nocfg = BusinessUnit.objects.create(
            domain=self.domain_a,
            group=self.live_1,
            code="NCF",
            name="No Currency Unit",
            connection_status=ConnectionStatus.OFFLINE,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/bua/entities/BUSINESS_UNIT/{bu_nocfg.id}/put-online/", {}, format="json").status_code,
            409,
        )

        # Fix sync_required -> Group Put Online brings bu_fin Online while excluding bu_nocfg honestly
        self.bu_fin.sync_required = False
        self.bu_fin.save(update_fields=["sync_required"])
        self.bu_ops.connection_status = ConnectionStatus.OFFLINE
        self.bu_ops.save(update_fields=["connection_status"])

        r_grp_on = self.client.post(
            f"/api/v1/bua/entities/GROUP/{self.live_1.id}/put-online/",
            {"comment": "Morning start"},
            format="json",
        )
        self.assertEqual(r_grp_on.status_code, 200, r_grp_on.data)
        self.assertEqual(r_grp_on.data["succeeded_count"], 2)
        self.assertEqual(r_grp_on.data["blocked_count"], 1)
        self.bu_fin.refresh_from_db()
        self.assertEqual(self.bu_fin.connection_status, ConnectionStatus.ONLINE)
        self.assertEqual(self.bu_fin.last_action_code, "BROUGHT_ONLINE")

        # Redundant Group Put Online when group & selected units are already Online -> 409
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/entities/GROUP/{self.live_1.id}/put-online/",
                {"business_unit_ids": [str(self.bu_fin.id)]},
                format="json",
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/bua/entities/GROUP/{self.live_1.id}/put-online/",
                {"business_unit_ids": []},
                format="json",
            ).status_code,
            409,
        )

    def test_default_bu_fallback_and_all_groups_offline_ux_context(self):
        self.client.force_authenticate(user=self.finance_a)

        # Cannot pick Store BU as default
        self.assertEqual(
            self.client.patch(
                "/api/v1/bua/sessions/context/",
                {"default_business_unit_id": str(self.bu_store.id)},
                format="json",
            ).status_code,
            403,  # non-admin financial user only sees authorized Live BUs anyway
        )

        # Set FIN as default BU
        r_set = self.client.patch(
            "/api/v1/bua/sessions/context/",
            {"default_business_unit_id": str(self.bu_fin.id)},
            format="json",
        )
        self.assertEqual(r_set.status_code, 200, r_set.data)
        self.assertTrue(r_set.data["default_usable"])
        self.assertFalse(r_set.data["fallback_required"])

        # Take FIN Offline -> fallback_required=True with OPS offered as available_online_units
        self.bu_fin.connection_status = ConnectionStatus.OFFLINE
        self.bu_fin.save(update_fields=["connection_status"])
        r_fb = self.client.get("/api/v1/bua/sessions/context/")
        self.assertTrue(r_fb.data["fallback_required"])
        self.assertFalse(r_fb.data["all_units_offline"])
        self.assertEqual([u["code"] for u in r_fb.data["available_online_units"]], ["OPS"])

        # Take all Live groups/BUs Offline -> non-admin cannot continue, admin CAN continue in BUA
        self.live_1.connection_status = ConnectionStatus.OFFLINE
        self.live_1.save(update_fields=["connection_status"])
        self.live_2.connection_status = ConnectionStatus.OFFLINE
        self.live_2.save(update_fields=["connection_status"])

        r_fin_off = self.client.get("/api/v1/bua/sessions/context/")
        self.assertTrue(r_fin_off.data["all_units_offline"])
        self.assertFalse(r_fin_off.data["can_enter_operations"])
        self.assertFalse(r_fin_off.data["can_continue_in_bua"])

        self.client.force_authenticate(user=self.admin_a)
        r_adm_off = self.client.get("/api/v1/bua/sessions/context/")
        self.assertTrue(r_adm_off.data["all_units_offline"])
        self.assertFalse(r_adm_off.data["all_online_unready"])
        self.assertTrue(r_adm_off.data["can_continue_in_bua"])

        # An Online Live BU with INCOMPLETE setup must NOT report all_units_offline=True
        self.live_1.connection_status = ConnectionStatus.ONLINE
        self.live_1.save(update_fields=["connection_status"])
        self.bu_ops.connection_status = ConnectionStatus.OFFLINE
        self.bu_ops.save(update_fields=["connection_status"])
        self.bu_fin.connection_status = ConnectionStatus.ONLINE
        self.bu_fin.setup_status = SetupStatus.INCOMPLETE
        self.bu_fin.save(update_fields=["connection_status", "setup_status"])
        r_unready = self.client.get("/api/v1/bua/sessions/context/")
        self.assertFalse(r_unready.data["all_units_offline"])
        self.assertTrue(r_unready.data["all_online_unready"])
        self.assertFalse(r_unready.data["can_enter_operations"])
        self.assertIn("FIN", r_unready.data["banner_message"])
