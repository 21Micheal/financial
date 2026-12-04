"""
accounts/internal_idp.py

Internal API for Keycloak live-authorization mappers (claims enrichment only).
Identity/passwords live in Keycloak; Hub owns RBAC membership.

Protected by a pre-shared API key (Authorization: Bearer ... or X-Api-Key).

SPI-oriented CRUD / password endpoints are retired (HTTP 410) — Keycloak no
longer federates users from this service.
"""

import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db.models import Q
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import User


_GONE = (
    "This endpoint is retired. Keycloak owns identity; use Keycloak Admin API "
    "or Hub admin sync. Only authorization lookup remains for token mappers."
)


class InternalIdpAPIView(APIView):
    """Base class: verifies the shared secret from either supported header."""
    authentication_classes = []
    permission_classes = []

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        from django.conf import settings
        expected = settings.FINANCIAL_INTERNAL_IDP_API_KEY
        authorization = request.headers.get("Authorization", "")
        bearer_key = authorization[7:] if authorization.startswith("Bearer ") else ""
        supplied = request.headers.get("X-Api-Key") or bearer_key
        if not expected or supplied != expected:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Invalid or missing API key.")


def _authorization_payload(user):
    """Shape read by FinancialRoleProtocolMapper."""
    return {
        "id": str(user.id),
        "financial_user_id": str(user.id),
        "email": user.email,
        "enabled": user.is_active,
        "financial_role": user.role,
        "organization_id": str(user.organization_id) if user.organization_id else None,
        "is_staff": user.is_staff,
        "is_superuser": user.is_superuser,
        "must_change_password": user.must_change_password,
        "has_usable_password": user.has_usable_password,
        "keycloak_id": user.keycloak_id,
    }


def _valid_email(value):
    try:
        validate_email(value)
    except DjangoValidationError:
        return False
    return True


def _gone(_request, *_args, **_kwargs):
    return Response({"detail": _GONE}, status=status.HTTP_410_GONE)


class InternalIdpUserLookupView(InternalIdpAPIView):
    get = _gone


class InternalIdpUserSearchView(InternalIdpAPIView):
    get = _gone


class InternalIdpValidatePasswordView(InternalIdpAPIView):
    post = _gone


class InternalIdpUserCreateView(InternalIdpAPIView):
    post = _gone


class InternalIdpUserProfileView(InternalIdpAPIView):
    patch = _gone


class InternalIdpUserPasswordView(InternalIdpAPIView):
    put = _gone


class InternalIdpUserAuthorizationView(InternalIdpAPIView):
    def get(self, request, user_id=None):
        user = None
        if user_id:
            try:
                uid = uuid.UUID(str(user_id))
            except ValueError:
                return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)
            user = User.objects.filter(id=uid).first()
        else:
            email = (request.query_params.get("email") or "").strip().lower()
            keycloak_id = (request.query_params.get("keycloak_id") or "").strip()
            if not email and not keycloak_id:
                return Response(
                    {"detail": "Provide user id, email, or keycloak_id."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            query = Q()
            if email:
                if not _valid_email(email):
                    return Response(
                        {"detail": "Enter a valid email address."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                query |= Q(email=email)
            if keycloak_id:
                query |= Q(keycloak_id=keycloak_id)
            user = User.objects.filter(query).first()

        if not user:
            return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(_authorization_payload(user))
