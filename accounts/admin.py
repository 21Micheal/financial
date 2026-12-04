"""
accounts/admin.py

The stock UserAdmin assumes a `username` field and a plain ModelAdmin would
store typed passwords unhashed, so this defines email-based forms that hash
passwords through Django's password machinery.

On save, users are synced to Keycloak (identity SoT) when Admin API sync is
configured. Local passwords remain for break-glass platform admins.
"""
import logging

from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import BaseUserCreationForm
from django.contrib.auth.forms import UserChangeForm as BaseUserChangeForm

from .keycloak_admin import KeycloakAdminError, sync_enabled, sync_user_to_keycloak
from .models import EmailOTP, User

logger = logging.getLogger(__name__)


class UserCreationForm(BaseUserCreationForm):
    class Meta:
        model = User
        fields = ("email", "first_name", "last_name", "role", "organization")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("A user with this email already exists.")
        return email


class UserChangeForm(BaseUserChangeForm):
    class Meta(BaseUserChangeForm.Meta):
        model = User
        field_classes = {}

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    ordering = ("email",)
    list_display = [
        "email", "first_name", "last_name", "role", "organization",
        "is_active", "is_staff", "keycloak_id",
    ]
    list_filter = ["role", "organization", "is_active", "is_staff", "is_superuser"]
    search_fields = ["email", "first_name", "last_name", "keycloak_id"]
    readonly_fields = ["id", "keycloak_id", "created_at", "updated_at", "last_login"]
    filter_horizontal = ("groups", "user_permissions")

    fieldsets = (
        (None, {"fields": ("id", "email", "password", "keycloak_id")}),
        ("Profile", {"fields": ("first_name", "last_name", "role", "organization")}),
        ("Access", {"fields": (
            "is_active", "is_staff", "is_superuser",
            "must_change_password", "password_changed_at", "groups", "user_permissions",
        )}),
        ("Timestamps", {"fields": ("last_login", "created_at", "updated_at")}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("email", "first_name", "last_name", "role", "organization", "password1", "password2"),
        }),
    )

    def save_model(self, request, obj, form, change):
        raw_password = None
        if not change and hasattr(form, "cleaned_data"):
            raw_password = form.cleaned_data.get("password1") or None
        elif change and form.cleaned_data.get("password") and form.cleaned_data["password"] != obj.password:
            # Password change via admin hash form — Django already hashed on form.save.
            raw_password = None

        super().save_model(request, obj, form, change)

        if not sync_enabled():
            return

        try:
            sync_user_to_keycloak(
                obj,
                password=raw_password,
                temporary_password=bool(raw_password) and not obj.is_platform_admin(),
                require_update_password=(not change) and not raw_password,
            )
            messages.info(request, f"Synced {obj.email} to Keycloak (sub={obj.keycloak_id}).")
        except KeycloakAdminError as exc:
            logger.exception("Keycloak sync failed for %s", obj.email)
            messages.error(request, f"Saved locally but Keycloak sync failed: {exc}")
