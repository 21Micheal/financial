"""Automatic provisioning of mandatory Ledger A and BU-wide LedgerSetup when a BusinessUnit is created."""
from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender="bua.BusinessUnit")
def provision_default_ledger_a_for_bu(sender, instance, created: bool, **kwargs):
    """Guarantee every Business Unit receives exactly one Ledger A (Actual) and a BU LedgerSetup baseline."""
    from .models import LedgerBook, LedgerBookStatus, LedgerSetup, LedgerType

    if not created:
        return

    LedgerBook.objects.get_or_create(
        business_unit=instance,
        ledger_code="A",
        defaults={
            "organization": instance.domain.organization,
            "domain": instance.domain,
            "ledger_name": "Actual Financial Ledger",
            "ledger_type": LedgerType.ACTUAL,
            "description": "Primary Actual financial ledger automatically created with the Business Unit.",
            "status": LedgerBookStatus.ACTIVE,
        },
    )
    LedgerSetup.objects.get_or_create(
        business_unit=instance,
        ledger_book__isnull=True,
        defaults={
            "organization": instance.domain.organization,
            "domain": instance.domain,
            "is_configured": False,
        },
    )
