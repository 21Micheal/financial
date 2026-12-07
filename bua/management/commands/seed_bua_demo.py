"""Seed idempotent sample Business Unit Groups & Business Units for manual testing."""
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from bua.models import (
    AuditEntityType,
    BusinessUnit,
    BusinessUnitGroup,
    ConnectionStatus,
    ConnectivityStatus,
    GroupType,
    SetupStatus,
)
from bua.services import get_or_create_domain_for_organization, record_bua_audit
from licensing.models import ClientOrganization


class Command(BaseCommand):
    help = "Seed idempotent sample BUA groups and business units for an organization."

    def add_arguments(self, parser):
        parser.add_argument("--org-code", help="Target ClientOrganization code (defaults to all active orgs).")

    def handle(self, *args, **options):
        org_code = options.get("org_code")
        orgs = ClientOrganization.objects.filter(is_active=True)
        if org_code:
            orgs = orgs.filter(code=org_code)
            if not orgs.exists():
                raise CommandError(f"Organization '{org_code}' not found.")

        for org in orgs:
            domain = get_or_create_domain_for_organization(org)
            live_grp, created = BusinessUnitGroup.objects.get_or_create(
                domain=domain,
                code="LIVE-CORE",
                defaults={
                    "name": "Core Live Operations",
                    "group_type": GroupType.LIVE,
                    "connection_status": ConnectionStatus.ONLINE,
                    "ssc_active": True,
                    "ssc_connectivity_status": ConnectivityStatus.CONFIGURED_DISCONNECTED,
                    "last_action_code": "SEED_GROUP",
                    "last_action_at": timezone.now(),
                    "last_action_comment": "Initial Live operations group",
                },
            )
            store_grp, _ = BusinessUnitGroup.objects.get_or_create(
                domain=domain,
                code="STORE-ARC",
                defaults={
                    "name": "Archive Store",
                    "group_type": GroupType.STORE,
                    "connection_status": ConnectionStatus.OFFLINE,
                    "sync_required": True,
                    "sync_reason": "Domain chart updates pending store sync",
                    "last_action_code": "SEED_GROUP",
                    "last_action_at": timezone.now(),
                    "last_action_comment": "Isolated Store environment",
                },
            )
            packed_grp, _ = BusinessUnitGroup.objects.get_or_create(
                domain=domain,
                code="PACK-TPL",
                defaults={
                    "name": "Packed Store Templates",
                    "group_type": GroupType.PACKED_STORE,
                    "connection_status": ConnectionStatus.OFFLINE,
                    "domain_snapshot": {"domain_code": domain.code, "language": domain.language_code},
                    "snapshot_captured_at": timezone.now(),
                    "last_action_code": "SEED_PACK",
                    "last_action_at": timezone.now(),
                    "last_action_comment": "Retains domain snapshot for transfer",
                },
            )

            sample_units = [
                (
                    live_grp,
                    "FIN",
                    "Group Finance HQ",
                    ConnectionStatus.ONLINE,
                    SetupStatus.READY,
                    False,
                    "",
                    True,
                    "Core corporate ledger entity",
                ),
                (
                    live_grp,
                    "OPS",
                    "Regional Operations",
                    ConnectionStatus.ONLINE,
                    SetupStatus.INCOMPLETE,
                    True,
                    "Currency period rates updated in Domain",
                    False,
                    "Pending domain synchronization",
                ),
                (
                    store_grp,
                    "FIN",
                    "Group Finance HQ (2025 Copy)",
                    ConnectionStatus.OFFLINE,
                    SetupStatus.READY,
                    True,
                    "Restored snapshot differs from current Domain",
                    False,
                    "Store copy mirroring FIN code",
                ),
                (
                    packed_grp,
                    "TPL",
                    "Standard Subsidiary Template",
                    ConnectionStatus.OFFLINE,
                    SetupStatus.READY,
                    False,
                    "",
                    False,
                    "Packed template for rollout",
                ),
            ]
            for grp, code, name, conn_status, setup_status, sync_req, sync_reason, ssc, comment in sample_units:
                bu, bu_created = BusinessUnit.objects.get_or_create(
                    group=grp,
                    code=code,
                    defaults={
                        "domain": domain,
                        "name": name,
                        "connection_status": conn_status,
                        "setup_status": setup_status,
                        "sync_required": sync_req,
                        "sync_reason": sync_reason,
                        "ssc_active": ssc,
                        "ssc_connectivity_status": (
                            ConnectivityStatus.CONFIGURED_DISCONNECTED
                            if ssc
                            else ConnectivityStatus.NOT_CONFIGURED
                        ),
                        "last_action_code": "SEED_BU",
                        "last_action_at": timezone.now(),
                        "last_action_comment": comment,
                    },
                )
                if bu_created:
                    record_bua_audit(
                        entity_type=AuditEntityType.BUSINESS_UNIT,
                        entity_id=str(bu.id),
                        entity_code=bu.code,
                        action_code="SEED_BU",
                        action_description=f"Seeded business unit {bu.code}",
                        domain=domain,
                        new_values={"group": grp.code, "group_type": grp.group_type},
                        comment=comment,
                    )

            self.stdout.write(self.style.SUCCESS(f"Seeded BUA hierarchy for {org.code} (created={created})."))
