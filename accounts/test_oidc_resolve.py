"""Tests for Keycloak sub → local Hub user resolution (strict allowlist)."""
from django.test import TestCase

from accounts.models import Role, User
from accounts.oidc_auth import resolve_financial_user


class ResolveFinancialUserTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="ada@example.com",
            password="secret-pass-123",
            first_name="Ada",
            last_name="Lovelace",
            role=Role.FINANCIAL_USER,
            keycloak_id="existing-sub",
        )

    def test_resolve_by_sub(self):
        user = resolve_financial_user({"sub": "existing-sub", "email": "other@example.com"})
        self.assertEqual(user.id, self.user.id)

    def test_resolve_by_email_binds_sub(self):
        unbound = User.objects.create_user(
            email="bob@example.com",
            password="secret-pass-123",
            first_name="Bob",
            last_name="B",
            role=Role.FINANCIAL_USER,
        )
        user = resolve_financial_user({"sub": "new-sub", "email": "bob@example.com"})
        self.assertEqual(user.id, unbound.id)
        unbound.refresh_from_db()
        self.assertEqual(unbound.keycloak_id, "new-sub")

    def test_strict_allowlist_rejects_unknown(self):
        with self.assertRaises(ValueError) as ctx:
            resolve_financial_user({"sub": "unknown", "email": "nobody@example.com"})
        self.assertIn("not provisioned", str(ctx.exception).lower())

    def test_legacy_financial_user_id_binds_sub(self):
        unbound = User.objects.create_user(
            email="cara@example.com",
            password="secret-pass-123",
            first_name="Cara",
            last_name="C",
            role=Role.FINANCIAL_USER,
        )
        user = resolve_financial_user({
            "sub": "cara-sub",
            "financial_user_id": str(unbound.id),
        })
        self.assertEqual(user.id, unbound.id)
        unbound.refresh_from_db()
        self.assertEqual(unbound.keycloak_id, "cara-sub")
