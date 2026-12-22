from django.apps import AppConfig


class LedgerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ledger"
    verbose_name = "Multi-Ledger Administration & Setup Dependencies"

    def ready(self):
        from . import signals  # noqa: F401
