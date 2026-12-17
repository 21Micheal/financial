"""
OIDC / Keycloak helpers for the financial hub PKCE token-exchange flow.

Split-horizon:
  JWKS fetch  → KEYCLOAK_INTERNAL_URL (http://keycloak:8080)
  issuer/aud  → KEYCLOAK_URL / OIDC_OP_ISSUER (http://localhost:8080/realms/idp-dev)
"""
from __future__ import annotations

import json
import logging
from typing import Any
from urllib.request import Request, urlopen

import jwt
from django.conf import settings
from django.core.cache import cache
from jwt.algorithms import RSAAlgorithm

logger = logging.getLogger(__name__)

_JWKS_CACHE_KEY = "oidc:keycloak:jwks"


def fetch_keycloak_jwks(*, force_refresh: bool = False) -> dict[str, Any]:
    if not force_refresh:
        cached = cache.get(_JWKS_CACHE_KEY)
        if cached is not None:
            return cached

    endpoint = settings.OIDC_OP_JWKS_ENDPOINT
    request = Request(endpoint, headers={"Accept": "application/json"})
    with urlopen(request, timeout=5) as response:
        jwks = json.loads(response.read().decode("utf-8"))
    cache.set(_JWKS_CACHE_KEY, jwks, timeout=settings.OIDC_JWKS_CACHE_TTL)
    return jwks


def _get_signing_key(raw_token: str, jwks: dict[str, Any]):
    header = jwt.get_unverified_header(raw_token)
    kid = header.get("kid")
    for key_data in jwks.get("keys", []):
        if key_data.get("kid") == kid:
            return RSAAlgorithm.from_jwk(json.dumps(key_data))
    raise jwt.exceptions.PyJWKClientError(f"No signing key found for kid={kid!r}.")


def validate_id_token(raw_token: str) -> dict[str, Any]:
    def _decode(jwks: dict) -> dict:
        signing_key = _get_signing_key(raw_token, jwks)
        return jwt.decode(
            raw_token,
            signing_key,
            algorithms=["RS256"],
            issuer=settings.OIDC_OP_ISSUER,
            audience=settings.OIDC_CLIENT_ID,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )

    try:
        return _decode(fetch_keycloak_jwks())
    except jwt.exceptions.PyJWKClientError:
        logger.info("JWKS kid miss — forcing refresh and retrying.")
        return _decode(fetch_keycloak_jwks(force_refresh=True))


def resolve_financial_user(claims: dict[str, Any]):
    """Map a Keycloak identity to a local Hub user (strict allowlist — never JIT-create).

    Match order:
      1. claims['sub'] → User.keycloak_id
      2. email → existing User; on success bind keycloak_id = sub (first link)
      3. optional legacy financial_user_id claim → User.id (also bind sub if present)
    """
    from .models import User

    sub = (claims.get("sub") or "").strip()
    email = (
        claims.get("email")
        or claims.get("preferred_username")
        or claims.get("username")
        or ""
    ).strip().lower()
    user_id = claims.get("financial_user_id")

    user = None
    if sub:
        user = User.objects.filter(keycloak_id=sub).first()

    if user is None and email:
        user = User.objects.filter(email=email).first()
        if user is not None and sub and user.keycloak_id != sub:
            user.keycloak_id = sub
            user.save(update_fields=["keycloak_id"])

    if user is None and user_id:
        user = User.objects.filter(id=user_id).first()
        if user is not None and sub and not user.keycloak_id:
            user.keycloak_id = sub
            user.save(update_fields=["keycloak_id"])

    if user is None:
        raise ValueError(
            "Your identity provider sign-in succeeded, but this account is not "
            "provisioned in the financial system yet. Ask a platform administrator "
            "to add your email, then try again."
        )
    return user
