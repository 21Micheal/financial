"""
Keycloak Admin REST client for Hub-driven user provisioning.

Identity (passwords, MFA, Entra linking) lives in Keycloak. This module only
creates/enables/disables Keycloak users and returns their `id` (= JWT `sub`).
"""
from __future__ import annotations

import json
import logging
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings

logger = logging.getLogger(__name__)


class KeycloakAdminError(RuntimeError):
    pass


def sync_enabled() -> bool:
    secret = getattr(settings, "KEYCLOAK_ADMIN_CLIENT_SECRET", "") or ""
    return bool(secret) and bool(getattr(settings, "KEYCLOAK_ADMIN_SYNC_ENABLED", True))


class KeycloakAdminClient:
    def __init__(self) -> None:
        self.internal_url = settings.KEYCLOAK_INTERNAL_URL.rstrip("/")
        self.realm = settings.KEYCLOAK_REALM
        self.client_id = settings.KEYCLOAK_ADMIN_CLIENT_ID
        self.client_secret = settings.KEYCLOAK_ADMIN_CLIENT_SECRET
        self._token: str | None = None

    def _token_url(self) -> str:
        return (
            f"{self.internal_url}/realms/{self.realm}"
            "/protocol/openid-connect/token"
        )

    def _admin_url(self, path: str) -> str:
        return f"{self.internal_url}/admin/realms/{self.realm}{path}"

    def _request(
        self,
        method: str,
        url: str,
        *,
        data: dict | None = None,
        form: dict | None = None,
        token: str | None = None,
        accept_statuses: tuple[int, ...] = (200, 201, 204),
    ) -> tuple[int, Any]:
        headers = {"Accept": "application/json"}
        body: bytes | None = None
        if form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urlencode(form).encode("utf-8")
        elif data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data).encode("utf-8")
        if token:
            headers["Authorization"] = f"Bearer {token}"

        request = Request(url, data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=10) as response:
                raw = response.read().decode("utf-8")
                payload = json.loads(raw) if raw else None
                return response.status, payload
        except HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            if exc.code not in accept_statuses:
                raise KeycloakAdminError(
                    f"Keycloak Admin API {method} {url} → HTTP {exc.code}: {err_body}"
                ) from exc
            payload = json.loads(err_body) if err_body else None
            return exc.code, payload
        except URLError as exc:
            raise KeycloakAdminError(f"Could not reach Keycloak Admin API: {exc}") from exc

    def get_access_token(self) -> str:
        if self._token:
            return self._token
        _, payload = self._request(
            "POST",
            self._token_url(),
            form={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
        )
        token = (payload or {}).get("access_token")
        if not token:
            raise KeycloakAdminError("Keycloak token response missing access_token.")
        self._token = token
        return token

    def find_user_by_email(self, email: str) -> dict | None:
        token = self.get_access_token()
        query = urlencode({"email": email, "exact": "true"})
        _, payload = self._request(
            "GET",
            self._admin_url(f"/users?{query}"),
            token=token,
        )
        if not payload:
            return None
        return payload[0]

    def get_user(self, user_id: str) -> dict | None:
        token = self.get_access_token()
        status, payload = self._request(
            "GET",
            self._admin_url(f"/users/{user_id}"),
            token=token,
            accept_statuses=(200, 404),
        )
        if status == 404:
            return None
        return payload

    def create_user(
        self,
        *,
        email: str,
        first_name: str = "",
        last_name: str = "",
        enabled: bool = True,
        email_verified: bool = True,
    ) -> str:
        token = self.get_access_token()
        status, _ = self._request(
            "POST",
            self._admin_url("/users"),
            data={
                "username": email,
                "email": email,
                "firstName": first_name or "",
                "lastName": last_name or "",
                "enabled": enabled,
                "emailVerified": email_verified,
            },
            token=token,
            accept_statuses=(201,),
        )
        # Location header is the reliable way to get the new id; re-query by email.
        existing = self.find_user_by_email(email)
        if not existing or not existing.get("id"):
            raise KeycloakAdminError(
                f"Created Keycloak user for {email} but could not resolve id (HTTP {status})."
            )
        return existing["id"]

    def update_user(self, user_id: str, **fields: Any) -> None:
        token = self.get_access_token()
        current = self.get_user(user_id)
        if current is None:
            raise KeycloakAdminError(f"Keycloak user {user_id} not found.")
        mapping = {
            "email": "email",
            "first_name": "firstName",
            "last_name": "lastName",
            "enabled": "enabled",
            "email_verified": "emailVerified",
            "username": "username",
        }
        for src, dest in mapping.items():
            if src in fields:
                current[dest] = fields[src]
        self._request(
            "PUT",
            self._admin_url(f"/users/{user_id}"),
            data=current,
            token=token,
            accept_statuses=(204,),
        )

    def set_enabled(self, user_id: str, enabled: bool) -> None:
        self.update_user(user_id, enabled=enabled)

    def set_password(self, user_id: str, password: str, *, temporary: bool = False) -> None:
        token = self.get_access_token()
        self._request(
            "PUT",
            self._admin_url(f"/users/{user_id}/reset-password"),
            data={"type": "password", "value": password, "temporary": temporary},
            token=token,
            accept_statuses=(204,),
        )

    def add_required_actions(self, user_id: str, actions: list[str]) -> None:
        current = self.get_user(user_id)
        if current is None:
            raise KeycloakAdminError(f"Keycloak user {user_id} not found.")
        existing = list(current.get("requiredActions") or [])
        for action in actions:
            if action not in existing:
                existing.append(action)
        token = self.get_access_token()
        current["requiredActions"] = existing
        self._request(
            "PUT",
            self._admin_url(f"/users/{user_id}"),
            data=current,
            token=token,
            accept_statuses=(204,),
        )

    def send_execute_actions_email(
        self,
        user_id: str,
        actions: list[str],
        *,
        client_id: str | None = None,
        redirect_uri: str | None = None,
        lifespan_seconds: int = 43200,
    ) -> None:
        """Email the user a Keycloak link to complete required actions (e.g. set password)."""
        token = self.get_access_token()
        query: dict[str, str] = {"lifespan": str(lifespan_seconds)}
        if client_id:
            query["client_id"] = client_id
        if redirect_uri:
            query["redirect_uri"] = redirect_uri
        self._request(
            "PUT",
            self._admin_url(f"/users/{user_id}/execute-actions-email?{urlencode(query)}"),
            data=actions,
            token=token,
            accept_statuses=(204, 200),
        )

    def ensure_user(
        self,
        *,
        email: str,
        first_name: str = "",
        last_name: str = "",
        enabled: bool = True,
        password: str | None = None,
        temporary_password: bool = False,
        require_update_password: bool = False,
        keycloak_id: str | None = None,
    ) -> str:
        """Create or update a Keycloak user; return Keycloak id (`sub`)."""
        existing = None
        if keycloak_id:
            existing = self.get_user(keycloak_id)
        if existing is None:
            existing = self.find_user_by_email(email)

        if existing:
            user_id = existing["id"]
            self.update_user(
                user_id,
                email=email,
                username=email,
                first_name=first_name,
                last_name=last_name,
                enabled=enabled,
            )
        else:
            user_id = self.create_user(
                email=email,
                first_name=first_name,
                last_name=last_name,
                enabled=enabled,
            )

        if password:
            self.set_password(user_id, password, temporary=temporary_password)
        elif require_update_password:
            self.add_required_actions(user_id, ["UPDATE_PASSWORD"])

        return user_id


def sync_user_to_keycloak(
    user,
    *,
    password: str | None = None,
    temporary_password: bool = False,
    require_update_password: bool = False,
) -> str | None:
    """Push a local Hub user to Keycloak and persist keycloak_id. Returns Keycloak id."""
    if not sync_enabled():
        logger.debug("Keycloak Admin sync disabled; skipping for %s", user.email)
        return user.keycloak_id

    client = KeycloakAdminClient()
    try:
        keycloak_id = client.ensure_user(
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
            enabled=user.is_active,
            password=password,
            temporary_password=temporary_password,
            require_update_password=require_update_password,
            keycloak_id=user.keycloak_id,
        )
    except KeycloakAdminError:
        logger.exception("Failed to sync user %s to Keycloak", user.email)
        raise

    if user.keycloak_id != keycloak_id:
        user.keycloak_id = keycloak_id
        user.save(update_fields=["keycloak_id"])
    return keycloak_id


def provision_keycloak_first_login(user) -> dict:
    """After Hub create: ensure Keycloak identity and a way to set the first password.

    Prefer Keycloak execute-actions email (UPDATE_PASSWORD). If realm email is not
    configured, set a one-time temporary password for the admin to share.

    Returns dict with keys: keycloak_id, invitation_sent, temporary_password (optional).
    """
    from django.utils.crypto import get_random_string

    if not sync_enabled():
        return {
            "keycloak_id": user.keycloak_id,
            "invitation_sent": False,
            "temporary_password": None,
            "detail": "Keycloak Admin sync is disabled.",
        }

    client = KeycloakAdminClient()
    keycloak_id = client.ensure_user(
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        enabled=user.is_active,
        require_update_password=True,
        keycloak_id=user.keycloak_id,
    )
    if user.keycloak_id != keycloak_id:
        user.keycloak_id = keycloak_id
        user.save(update_fields=["keycloak_id"])

    hub_url = (getattr(settings, "FRONTEND_URL", "") or "").rstrip("/")
    redirect_uri = f"{hub_url}/login" if hub_url else None
    oidc_client = getattr(settings, "OIDC_CLIENT_ID", "financial-client")

    try:
        client.send_execute_actions_email(
            keycloak_id,
            ["UPDATE_PASSWORD"],
            client_id=oidc_client,
            redirect_uri=redirect_uri,
        )
        return {
            "keycloak_id": keycloak_id,
            "invitation_sent": True,
            "temporary_password": None,
        }
    except KeycloakAdminError:
        logger.warning(
            "execute-actions-email failed for %s; falling back to temporary password",
            user.email,
            exc_info=True,
        )

    temp_password = get_random_string(
        length=12,
        allowed_chars="abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789!@#$",
    )
    client.set_password(keycloak_id, temp_password, temporary=True)
    return {
        "keycloak_id": keycloak_id,
        "invitation_sent": False,
        "temporary_password": temp_password,
    }
