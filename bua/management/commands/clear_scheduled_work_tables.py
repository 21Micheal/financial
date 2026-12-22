"""
bua/management/commands/clear_scheduled_work_tables.py

Run scheduled Work Table Cleanup for Domains/Business Units where WorkTableCleanupPolicy.is_scheduled=True.
Usage:
  python manage.py clear_scheduled_work_tables
  python manage.py clear_scheduled_work_tables --organization ACME --dry-run
"""
from django.core.management.base import BaseCommand

from bua.models import WorkTableCleanupPolicy
from bua.services_advanced import execute_clear_work_tables


class Command(BaseCommand):
    help = "Execute scheduled BUA Work Table cleanup policies (WorkTableCleanupPolicy.is_scheduled=True)."

    def add_arguments(self, parser):
        parser.add_argument("--organization", type=str, default="", help="Optional ClientOrganization code filter")
        parser.add_argument("--dry-run", action="store_true", help="Preview eligible row counts without deleting")

    def handle(self, *args, **options):
        org_code = (options.get("organization") or "").strip().upper()
        dry_run = bool(options.get("dry_run"))

        qs = WorkTableCleanupPolicy.objects.select_related(
            "domain", "domain__organization", "business_unit"
        ).filter(is_scheduled=True)
        if org_code:
            qs = qs.filter(domain__organization__code__iexact=org_code)

        policies = list(qs)
        if not policies:
            self.stdout.write("No scheduled work-table cleanup policies matched.")
            return

        total_cleared = 0
        for policy in policies:
            res = execute_clear_work_tables(
                domain=policy.domain,
                business_unit=policy.business_unit,
                dry_run=dry_run,
                confirm_execute=not dry_run,
                comment="Scheduled Work Table Cleanup",
                actor=None,
                system_run=True,
            )
            scope = policy.business_unit.code if policy.business_unit_id else policy.domain.code
            if dry_run:
                self.stdout.write(
                    f"[DRY-RUN] {policy.domain.organization.code} / {scope}: {res['total_eligible']} row(s) eligible"
                )
            else:
                deleted = int(res.get("total_deleted") or 0)
                total_cleared += deleted
                self.stdout.write(
                    f"[EXECUTED] {policy.domain.organization.code} / {scope}: {deleted} row(s) cleared"
                )

        if not dry_run:
            self.stdout.write(self.style.SUCCESS(f"Scheduled cleanup finished: {total_cleared} total row(s) cleared."))
