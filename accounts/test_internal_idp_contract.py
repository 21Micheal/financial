"""Contract tests for the Keycloak live-authorization mapper API (authorization only)."""
import uuid

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import Role, User

AUTH = {"HTTP_AUTHORIZATION": "Bearer contract-test-key"}


@override_settings(FINANCIAL_INTERNAL_IDP_API_KEY="contract-test-key")
class InternalIdpContractTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email="ada@example.com", password="secret-pass-123",
            first_name="Ada", last_name="Lovelace", role=Role.FINANCIAL_USER,
            keycloak_id="kc-ada-sub",
        )

    def test_authorization_payload_matches_mapper(self):
        for url in (
            f"/api/v1/internal/idp/users/{self.user.id}/authorization/",
            "/api/v1/internal/idp/users/authorization/?email=ada@example.com",
            "/api/v1/internal/idp/users/authorization/?keycloak_id=kc-ada-sub",
        ):
            data = self.client.get(url, **AUTH).data
            self.assertEqual(data["financial_role"], "financial_user")
            self.assertEqual(data["financial_user_id"], str(self.user.id))
            self.assertIs(data["enabled"], True)
            self.assertIn("organization_id", data)
            self.assertIn("is_staff", data)
            self.assertIn("has_usable_password", data)
            self.assertEqual(data["keycloak_id"], "kc-ada-sub")

    def test_authorization_reports_disabled_user(self):
        self.user.is_active = False
        self.user.save()
        data = self.client.get(f"/api/v1/internal/idp/users/{self.user.id}/authorization/", **AUTH).data
        self.assertIs(data["enabled"], False)

    def test_has_usable_password_for_microsoft_users(self):
        self.user.has_usable_password = False
        self.user.must_change_password = True
        self.user.save()
        data = self.client.get(f"/api/v1/internal/idp/users/{self.user.id}/authorization/", **AUTH).data
        self.assertIs(data["has_usable_password"], False)

        self.client.force_authenticate(user=self.user)
        me_data = self.client.get("/api/v1/auth/me/").data
        self.assertIs(me_data["must_change_password"], False)
        self.assertIs(me_data["has_usable_password"], False)

    def test_authorization_unknown_user_is_404(self):
        response = self.client.get(
            f"/api/v1/internal/idp/users/{uuid.uuid4()}/authorization/", **AUTH
        )
        self.assertEqual(response.status_code, 404)

    def test_authorization_without_identifiers_is_400(self):
        self.assertEqual(
            self.client.get("/api/v1/internal/idp/users/authorization/", **AUTH).status_code,
            400,
        )

    def test_retired_spi_endpoints_are_410(self):
        cases = [
            ("get", "/api/v1/internal/idp/users/lookup/", {"email": self.user.email}),
            ("get", "/api/v1/internal/idp/users/search/", {"q": "ada"}),
            ("post", "/api/v1/internal/idp/users/validate-password/", {"username": "ada@example.com", "password": "x"}),
            ("post", "/api/v1/internal/idp/users/", {"email": "new@example.com"}),
            ("patch", f"/api/v1/internal/idp/users/{self.user.id}/", {"first_name": "A"}),
            ("put", f"/api/v1/internal/idp/users/{self.user.id}/password/", {"password": "a-Long-Enough-Passphrase-42"}),
        ]
        for method, url, payload in cases:
            if method == "get":
                response = self.client.get(url, payload, **AUTH)
            elif method == "post":
                response = self.client.post(url, payload, format="json", **AUTH)
            elif method == "patch":
                response = self.client.patch(url, payload, format="json", **AUTH)
            else:
                response = self.client.put(url, payload, format="json", **AUTH)
            self.assertEqual(response.status_code, 410, msg=f"{method.upper()} {url}")

    def test_missing_or_wrong_key_is_rejected(self):
        self.assertEqual(
            self.client.get(
                "/api/v1/internal/idp/users/authorization/",
                {"email": self.user.email},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/internal/idp/users/authorization/",
                {"email": self.user.email},
                HTTP_AUTHORIZATION="Bearer wrong",
            ).status_code,
            403,
        )
