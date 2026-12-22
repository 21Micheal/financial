"""
bua/permissions.py

Tenant-isolated, role-aware authorization for Business Unit Administration.

Roles:
  - platform_admin : Cross-organization administration (explicitly audited)
  - admin          : Full BUA administration within own ClientOrganization
  - financial_user : Access to explicitly authorized LIVE Business Units in own org
  - auditor        : Read-only access to explicitly authorized Business Units & audit logs in own org
"""
from __future__ import annotations

from django.db.models import Q
from rest_framework.permissions import BasePermission

from accounts.models import Role

ADMIN_ROLES = frozenset({Role.PLATFORM_ADMIN, Role.ADMIN})
READ_ROLES = frozenset({Role.PLATFORM_ADMIN, Role.ADMIN, Role.FINANCIAL_USER, "finance_user", Role.AUDITOR})


def normalized_role(user) -> str:
    if not user or not user.is_authenticated:
        return ""
    role = getattr(user, "role", "") or ""
    if role == "finance_user":
        return Role.FINANCIAL_USER
    return role


def is_platform_admin(user) -> bool:
    return bool(user and user.is_authenticated and normalized_role(user) == Role.PLATFORM_ADMIN)


def is_org_admin(user) -> bool:
    return bool(user and user.is_authenticated and normalized_role(user) == Role.ADMIN)


def is_bua_admin(user) -> bool:
    return bool(user and user.is_authenticated and normalized_role(user) in ADMIN_ROLES)


def user_capability_map(user) -> dict[str, bool]:
    """Return granular BUA capability flags for the authenticated user."""
    role = normalized_role(user)
    is_admin = role in ADMIN_ROLES
    return {
        "can_view_dashboard": role in READ_ROLES,
        "can_switch_organization": role == Role.PLATFORM_ADMIN,
        "can_create_group": is_admin,
        "can_amend_group": is_admin,
        "can_rename_group": is_admin,
        "can_create_bu": is_admin,
        "can_amend_bu": is_admin,
        "can_manage_bun": is_admin,
        "can_manage_addresses": is_admin,
        "can_copy_bu": is_admin,
        "can_move_bu": is_admin,
        "can_change_status": is_admin,
        "can_take_offline": is_admin,
        "can_put_online": is_admin,
        "can_force_disconnect": is_admin,
        "can_synchronize_bu": is_admin,
        "can_resolve_sync": is_admin,
        "can_archive_bu": is_admin,
        "can_delete_archive": is_admin,
        "can_switch_off_archive_auditing": role == Role.PLATFORM_ADMIN,
        "can_view_archive_history": role in READ_ROLES,
        "can_view_archive_failures": role in {Role.PLATFORM_ADMIN, Role.ADMIN, Role.AUDITOR},
        "can_pack_bu": is_admin,
        "can_convert_store_group": is_admin,
        "can_delete_bu": is_admin,
        "can_access_advanced_admin": is_admin,
        "can_check_referential_integrity": is_admin,
        "can_enable_trusted_constraints": is_admin,
        "can_clear_work_tables": is_admin,
        "can_perform_housekeeping": is_admin,
        "can_update_base_language": is_admin,
        "can_amend_base_language": is_admin,
        "can_recreate_foreign_keys": is_admin,
        "can_configure_ssc": is_admin,
        # Phase 7: Multi-Ledger & Setup Dependencies
        "can_view_ledger_books": role in READ_ROLES,
        "can_create_budget_ledger": is_admin,
        "can_amend_ledger": is_admin,
        "can_deactivate_ledger": is_admin,
        "can_manage_budget_labels": is_admin,
        "can_configure_ledger_setup": is_admin,
        "can_assign_budget_ledgers": is_admin,
        "can_manage_report_models": is_admin,
        "can_regenerate_filter_dictionary": is_admin,
        "can_view_ledger_audit": role in {Role.PLATFORM_ADMIN, Role.ADMIN, Role.AUDITOR},
        "can_view_setup_readiness": role in READ_ROLES,
        "can_view_jobs": role in READ_ROLES,
        "can_view_audit": role in {Role.PLATFORM_ADMIN, Role.ADMIN, Role.AUDITOR},
        "can_view_bua_history": role in {Role.PLATFORM_ADMIN, Role.ADMIN, Role.AUDITOR},
        "can_generate_report": role in READ_ROLES,
        "is_read_only": not is_admin,
    }


def scope_domains_for_user(user, organization_id=None):
    """Return Domain queryset strictly isolated by tenant & role."""
    from .models import Domain

    if not user or not user.is_authenticated or normalized_role(user) not in READ_ROLES:
        return Domain.objects.none()

    qs = Domain.objects.select_related("organization")
    if is_platform_admin(user):
        if organization_id:
            return qs.filter(organization_id=organization_id)
        return qs

    if not user.organization_id:
        return Domain.objects.none()
    if organization_id and str(organization_id) != str(user.organization_id):
        return Domain.objects.none()
    return qs.filter(organization_id=user.organization_id)


def scope_business_units_for_user(user, domain=None):
    """Return BusinessUnit queryset enforced by tenant, role, DataAccessGroup, and explicit grants."""
    from .models import BusinessUnit, GroupType

    if not user or not user.is_authenticated:
        return BusinessUnit.objects.none()

    role = normalized_role(user)
    if role not in READ_ROLES:
        return BusinessUnit.objects.none()

    qs = BusinessUnit.objects.select_related(
        "domain", "domain__organization", "group", "data_access_group", "bun_config"
    )
    if domain is not None:
        qs = qs.filter(domain=domain)

    if role == Role.PLATFORM_ADMIN:
        return qs

    if not user.organization_id:
        return BusinessUnit.objects.none()

    qs = qs.filter(domain__organization_id=user.organization_id)

    if role == Role.ADMIN:
        return qs

    # financial_user and auditor require explicit authorization via DataAccessGroup or BusinessUnitUserAccess
    explicit_auth_filter = Q(user_access_grants__user=user) | Q(
        data_access_group__is_active=True,
        data_access_group__memberships__user=user,
    )
    qs = qs.filter(explicit_auth_filter).distinct()

    if role == Role.FINANCIAL_USER:
        qs = qs.filter(group__group_type=GroupType.LIVE)

    return qs


def scope_groups_for_user(user, domain=None):
    """Return BusinessUnitGroup queryset scoped by tenant and user access."""
    from .models import BusinessUnitGroup

    if not user or not user.is_authenticated:
        return BusinessUnitGroup.objects.none()

    role = normalized_role(user)
    if role not in READ_ROLES:
        return BusinessUnitGroup.objects.none()

    qs = BusinessUnitGroup.objects.select_related("domain", "domain__organization")
    if domain is not None:
        qs = qs.filter(domain=domain)

    if role == Role.PLATFORM_ADMIN:
        return qs

    if not user.organization_id:
        return BusinessUnitGroup.objects.none()

    qs = qs.filter(domain__organization_id=user.organization_id)

    if role == Role.ADMIN:
        return qs

    authorized_bu_ids = scope_business_units_for_user(user, domain=domain).values_list("group_id", flat=True)
    return qs.filter(id__in=authorized_bu_ids).distinct()


class CanViewBUADashboard(BasePermission):
    """Allow platform_admin, admin, financial_user, and auditor (with org assignment for non-platform)."""

    def has_permission(self, request, view):
        user = request.user
        role = normalized_role(user)
        if role not in READ_ROLES:
            return False
        if role != Role.PLATFORM_ADMIN and not getattr(user, "organization_id", None):
            return False
        return True


class CanAdministerBUA(BasePermission):
    """Allow only platform_admin and organization admin."""

    def has_permission(self, request, view):
        user = request.user
        if not is_bua_admin(user):
            return False
        if not is_platform_admin(user) and not getattr(user, "organization_id", None):
            return False
        return True


class CanViewBUAAudit(BasePermission):
    """Allow platform_admin, admin, and auditor to read BUA audit history."""

    def has_permission(self, request, view):
        user = request.user
        role = normalized_role(user)
        if role not in {Role.PLATFORM_ADMIN, Role.ADMIN, Role.AUDITOR}:
            return False
        if role != Role.PLATFORM_ADMIN and not getattr(user, "organization_id", None):
            return False
        return True
