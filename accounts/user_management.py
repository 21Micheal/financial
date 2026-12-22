"""
Hub user management API — Hub is the source of truth for application roles.

Keycloak only stores identity (login / MFA / Microsoft). Role, organization, and
active status are assigned here. Platform admins manage all users; org admins
manage users in their organization. New users default to financial_user.
"""
from __future__ import annotations

import logging
import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import IntegrityError
from django.db.models import Q
from rest_framework import status
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEvent, AuditLog
from licensing.models import ClientOrganization

from .keycloak_admin import (
    KeycloakAdminError,
    provision_keycloak_first_login,
    sync_enabled,
    sync_user_to_keycloak,
)
from .models import Role, User

logger = logging.getLogger(__name__)


class CanManageUsers(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.role in (Role.PLATFORM_ADMIN, Role.ADMIN)
        )


def _admin_user_payload(user: User) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "role": user.role,
        "organization_id": str(user.organization_id) if user.organization_id else None,
        "organization_name": user.organization.name if user.organization_id else None,
        "is_active": user.is_active,
        "keycloak_id": user.keycloak_id,
        "is_staff": user.is_staff,
        "is_superuser": user.is_superuser,
    }


def _managed_queryset(actor: User):
    qs = User.objects.select_related("organization").order_by("email")
    if actor.role == Role.PLATFORM_ADMIN:
        return qs
    if actor.organization_id:
        return qs.filter(organization_id=actor.organization_id)
    return qs.none()


def _valid_email(value: str) -> bool:
    try:
        validate_email(value)
    except DjangoValidationError:
        return False
    return True


class OrganizationListView(APIView):
    """Organizations available when assigning users."""
    permission_classes = [IsAuthenticated, CanManageUsers]

    def get(self, request):
        qs = ClientOrganization.objects.filter(is_active=True).order_by("name")
        if request.user.role != Role.PLATFORM_ADMIN:
            if not request.user.organization_id:
                return Response([])
            qs = qs.filter(id=request.user.organization_id)
        return Response([
            {"id": str(org.id), "name": org.name, "code": org.code}
            for org in qs
        ])


class ManagedUserListCreateView(APIView):
    permission_classes = [IsAuthenticated, CanManageUsers]

    def get(self, request):
        q = (request.query_params.get("q") or "").strip().lower()
        users = _managed_queryset(request.user)
        if q:
            users = users.filter(
                Q(email__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q)
            ).order_by("email")
        return Response({"count": users.count(), "results": [_admin_user_payload(u) for u in users]})

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        first_name = (request.data.get("first_name") or "").strip()
        last_name = (request.data.get("last_name") or "").strip()
        role = (request.data.get("role") or Role.FINANCIAL_USER).strip()
        organization_id = request.data.get("organization_id") or None
        is_active = bool(request.data.get("is_active", True))

        if not email or not _valid_email(email):
            return Response({"detail": "A valid email is required."}, status=status.HTTP_400_BAD_REQUEST)
        if not first_name or not last_name:
            return Response({"detail": "first_name and last_name are required."}, status=status.HTTP_400_BAD_REQUEST)
        if role not in Role.values:
            return Response({"detail": f"Invalid role. Choose one of: {', '.join(Role.values)}"}, status=status.HTTP_400_BAD_REQUEST)

        actor = request.user
        if actor.role != Role.PLATFORM_ADMIN:
            if role == Role.PLATFORM_ADMIN:
                return Response({"detail": "Org admins cannot create platform administrators."}, status=status.HTTP_403_FORBIDDEN)
            organization_id = str(actor.organization_id) if actor.organization_id else None
            if not organization_id:
                return Response({"detail": "Your account has no organization; cannot create users."}, status=status.HTTP_400_BAD_REQUEST)

        organization = None
        if organization_id:
            try:
                organization = ClientOrganization.objects.get(id=uuid.UUID(str(organization_id)), is_active=True)
            except (ValueError, ClientOrganization.DoesNotExist):
                return Response({"detail": "Organization not found."}, status=status.HTTP_400_BAD_REQUEST)
            if actor.role != Role.PLATFORM_ADMIN and organization.id != actor.organization_id:
                return Response({"detail": "Cannot assign users outside your organization."}, status=status.HTTP_403_FORBIDDEN)

        if User.objects.filter(email__iexact=email).exists():
            return Response({"detail": "A user with that email already exists."}, status=status.HTTP_409_CONFLICT)

        try:
            user = User.objects.create_user(
                email=email,
                password=None,
                first_name=first_name,
                last_name=last_name,
                role=role,
                organization=organization,
                is_active=is_active,
                must_change_password=False,
                has_usable_password=False,
                is_staff=(role == Role.PLATFORM_ADMIN),
                is_superuser=(role == Role.PLATFORM_ADMIN),
            )
        except IntegrityError:
            return Response({"detail": "A user with that email already exists."}, status=status.HTTP_409_CONFLICT)

        invite: dict = {
            "invitation_sent": False,
            "temporary_password": None,
        }
        try:
            if sync_enabled():
                invite = provision_keycloak_first_login(user)
        except KeycloakAdminError as exc:
            logger.exception("Keycloak sync failed after creating %s", email)
            # Keep local allowlist row; surface warning so admin can retry sync
            AuditLog.objects.create(
                event=AuditEvent.USER_CREATED,
                actor=actor,
                changes={"email": email, "role": role, "keycloak_sync": "failed", "error": str(exc)},
            )
            payload = _admin_user_payload(user)
            payload["warning"] = f"User saved locally but Keycloak sync failed: {exc}"
            return Response(payload, status=status.HTTP_201_CREATED)

        AuditLog.objects.create(
            event=AuditEvent.USER_CREATED,
            actor=actor,
            changes={
                "email": email,
                "role": role,
                "organization_id": str(organization.id) if organization else None,
                "keycloak_id": user.keycloak_id,
                "invitation_sent": invite.get("invitation_sent"),
                "temporary_password_issued": bool(invite.get("temporary_password")),
                "source": "hub_ui",
            },
        )
        payload = _admin_user_payload(user)
        payload["invitation_sent"] = bool(invite.get("invitation_sent"))
        if invite.get("temporary_password"):
            payload["temporary_password"] = invite["temporary_password"]
            payload["warning"] = (
                "Keycloak could not email a set-password link (check realm SMTP). "
                "Share the temporary password with the user; they must change it on first sign-in."
            )
        elif payload.get("invitation_sent"):
            payload["detail"] = (
                "User provisioned. They will receive a Keycloak email to set their password, "
                "or they can use Continue with Microsoft if that account matches this email."
            )
        return Response(payload, status=status.HTTP_201_CREATED)


class ManagedUserDetailView(APIView):
    permission_classes = [IsAuthenticated, CanManageUsers]

    def _get_user(self, request, user_id: str):
        try:
            uid = uuid.UUID(str(user_id))
        except ValueError:
            return None
        return _managed_queryset(request.user).filter(id=uid).first()

    def patch(self, request, user_id):
        user = self._get_user(request, user_id)
        if not user:
            return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)

        actor = request.user
        update_fields: list[str] = []
        changes: dict = {}

        if "first_name" in request.data:
            value = str(request.data.get("first_name") or "").strip()
            if not value:
                return Response({"detail": "first_name cannot be blank."}, status=status.HTTP_400_BAD_REQUEST)
            if user.first_name != value:
                user.first_name = value
                update_fields.append("first_name")
                changes["first_name"] = value

        if "last_name" in request.data:
            value = str(request.data.get("last_name") or "").strip()
            if not value:
                return Response({"detail": "last_name cannot be blank."}, status=status.HTTP_400_BAD_REQUEST)
            if user.last_name != value:
                user.last_name = value
                update_fields.append("last_name")
                changes["last_name"] = value

        if "role" in request.data:
            role = str(request.data.get("role") or "").strip()
            if role not in Role.values:
                return Response({"detail": "Invalid role."}, status=status.HTTP_400_BAD_REQUEST)
            if actor.role != Role.PLATFORM_ADMIN and role == Role.PLATFORM_ADMIN:
                return Response({"detail": "Org admins cannot assign platform_admin."}, status=status.HTTP_403_FORBIDDEN)
            if user.id == actor.id and role != user.role:
                return Response(
                    {"detail": "You cannot change your own role."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if user.role != role:
                user.role = role
                update_fields.append("role")
                changes["role"] = role
                # Hub is SoT for roles; keep Django staff flags aligned with platform_admin only.
                want_staff = role == Role.PLATFORM_ADMIN
                if user.is_staff != want_staff:
                    user.is_staff = want_staff
                    update_fields.append("is_staff")
                if user.is_superuser != want_staff:
                    user.is_superuser = want_staff
                    update_fields.append("is_superuser")

        if "is_active" in request.data:
            value = bool(request.data.get("is_active"))
            if user.is_active != value:
                if user.id == actor.id and not value:
                    return Response({"detail": "You cannot deactivate your own account."}, status=status.HTTP_400_BAD_REQUEST)
                user.is_active = value
                update_fields.append("is_active")
                changes["is_active"] = value

        if "organization_id" in request.data and actor.role == Role.PLATFORM_ADMIN:
            raw = request.data.get("organization_id")
            if raw in (None, ""):
                if user.organization_id is not None:
                    user.organization = None
                    update_fields.append("organization")
                    changes["organization_id"] = None
            else:
                try:
                    organization = ClientOrganization.objects.get(id=uuid.UUID(str(raw)), is_active=True)
                except (ValueError, ClientOrganization.DoesNotExist):
                    return Response({"detail": "Organization not found."}, status=status.HTTP_400_BAD_REQUEST)
                if user.organization_id != organization.id:
                    user.organization = organization
                    update_fields.append("organization")
                    changes["organization_id"] = str(organization.id)

        if update_fields:
            user.save(update_fields=list(dict.fromkeys(update_fields)))
            AuditLog.objects.create(
                event=AuditEvent.USER_DEACTIVATED if changes.get("is_active") is False
                else AuditEvent.USER_ACTIVATED if changes.get("is_active") is True
                else AuditEvent.USER_UPDATED,
                actor=actor,
                changes={"user_id": str(user.id), **changes, "source": "hub_ui"},
            )

        try:
            if sync_enabled():
                sync_user_to_keycloak(user)
        except KeycloakAdminError as exc:
            logger.exception("Keycloak sync failed updating %s", user.email)
            payload = _admin_user_payload(user)
            payload["warning"] = f"Local update saved but Keycloak sync failed: {exc}"
            return Response(payload)

        return Response(_admin_user_payload(user))
