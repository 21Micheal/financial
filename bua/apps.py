from django.apps import AppConfig


class BuaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "bua"
    verbose_name = "Business Unit Administration"

    def ready(self):
        import bua.signals  # noqa: F401
