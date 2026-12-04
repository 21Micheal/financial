"""
One-time / ops command: ensure every local Hub user exists in Keycloak.

Does NOT import Django password hashes (incompatible with Keycloak credentials).
Users without a Keycloak password get UPDATE_PASSWORD required action unless
--skip-required-actions is passed (e.g. Microsoft-only users).

Usage:
  python manage.py sync_users_to_keycloak
  python manage.py sync_users_to_keycloak --dry-run
  python manage.py sync_users_to_keycloak --skip-required-actions
"""
from django.core.management.base import BaseCommand, CommandError

from accounts.keycloak_admin import KeycloakAdminError, sync_enabled, sync_user_to_keycloak
from accounts.models import User


class Command(BaseCommand):
    help = "Create/link Keycloak users for local Hub users (no password-hash import)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print actions without calling Keycloak or writing keycloak_id.",
        )
        parser.add_argument(
            "--skip-required-actions",
            action="store_true",
            help="Do not set UPDATE_PASSWORD on newly linked users.",
        )
        parser.add_argument(
            "--only-missing",
            action="store_true",
            help="Only process users that do not yet have keycloak_id.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        skip_actions = options["skip_required_actions"]
        only_missing = options["only_missing"]

        if not dry_run and not sync_enabled():
            raise CommandError(
                "Keycloak Admin sync is disabled. Set KEYCLOAK_ADMIN_CLIENT_SECRET "
                "and KEYCLOAK_ADMIN_SYNC_ENABLED=true."
            )

        qs = User.objects.all().order_by("email")
        if only_missing:
            from django.db.models import Q
            qs = qs.filter(Q(keycloak_id__isnull=True) | Q(keycloak_id=""))

        created = 0
        linked = 0
        failed = 0

        for user in qs:
            had_id = bool(user.keycloak_id)
            if dry_run:
                action = "link-existing" if had_id else "create-or-link"
                self.stdout.write(f"[dry-run] {action} {user.email} (keycloak_id={user.keycloak_id or '-'})")
                continue

            try:
                keycloak_id = sync_user_to_keycloak(
                    user,
                    require_update_password=not skip_actions and not had_id,
                )
            except KeycloakAdminError as exc:
                failed += 1
                self.stderr.write(self.style.ERROR(f"FAIL {user.email}: {exc}"))
                continue

            if had_id:
                linked += 1
                self.stdout.write(f"updated {user.email} → {keycloak_id}")
            else:
                created += 1
                self.stdout.write(self.style.SUCCESS(f"synced {user.email} → {keycloak_id}"))

        if dry_run:
            self.stdout.write(self.style.WARNING(f"Dry run complete ({qs.count()} users)."))
            return

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. synced_new_or_bound={created} updated={linked} failed={failed}"
            )
        )
