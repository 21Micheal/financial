"""Tests for Hub UI user management API."""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import Role, User
from licensing.models import ClientOrganization


@override_settings(KEYCLOAK_ADMIN_SYNC_ENABLED=False, KEYCLOAK_ADMIN_CLIENT_SECRET="")
class ManagedUserApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.org = ClientOrganization.objects.create(
            name="Acme", code="acme", contact_email="ops@acme.test",
        )
        self.admin = User.objects.create_user(
            email="admin@acme.test",
            password="secret-pass-123",
            first_name="Ada",
            last_name="Admin",
            role=Role.PLATFORM_ADMIN,
            organization=self.org,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_authenticate(user=self.admin)

    def test_create_user(self):
        response = self.client.post(
            "/api/v1/auth/users/",
            {
                "email": "michael.wanjala@flaxem.co.ke",
                "first_name": "Michael",
                "last_name": "Wanjala",
                "role": "platform_admin",
                "organization_id": str(self.org.id),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["email"], "michael.wanjala@flaxem.co.ke")
        self.assertTrue(response.data["is_active"])
        user = User.objects.get(email="michael.wanjala@flaxem.co.ke")
        self.assertFalse(user.has_usable_password)
        self.assertEqual(user.role, Role.PLATFORM_ADMIN)

    def test_list_users(self):
        response = self.client.get("/api/v1/auth/users/")
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.data["count"], 1)

    def test_deactivate_user(self):
        target = User.objects.create_user(
            email="target@acme.test",
            password=None,
            first_name="T",
            last_name="User",
            role=Role.FINANCIAL_USER,
            organization=self.org,
            has_usable_password=False,
        )
        response = self.client.patch(
            f"/api/v1/auth/users/{target.id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        target.refresh_from_db()
        self.assertFalse(target.is_active)

    def test_financial_user_forbidden(self):
        regular = User.objects.create_user(
            email="user@acme.test",
            password="secret-pass-123",
            first_name="U",
            last_name="Ser",
            role=Role.FINANCIAL_USER,
            organization=self.org,
        )
        self.client.force_authenticate(user=regular)
        response = self.client.get("/api/v1/auth/users/")
        self.assertEqual(response.status_code, 403)
