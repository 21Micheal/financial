"""Signals for Business Unit Administration (auto-provision 1 Domain per ClientOrganization)."""
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from licensing.models import ClientOrganization


@receiver(post_save, sender=ClientOrganization)
def ensure_organization_domain(sender, instance: ClientOrganization, created: bool, **kwargs):
    """Guarantee every ClientOrganization owns exactly one root Domain."""
    from .models import Domain

    if created:
        Domain.objects.get_or_create(
            organization=instance,
            defaults={
                "code": "DOMAIN",
                "name": f"{instance.name} Domain",
                "last_action_code": "PROVISION",
                "last_action_at": timezone.now(),
                "last_action_comment": "Auto-provisioned root Domain for organization",
            },
        )


def ensure_business_unit_config(sender, instance, created: bool, **kwargs):
    """Guarantee every BusinessUnit has a 1:1 BusinessUnitConfig record."""
    from .models import BusinessUnitConfig

    if created:
        BusinessUnitConfig.objects.get_or_create(business_unit=instance)


def connect_bua_signals():
    from .models import BusinessUnit

    post_save.connect(ensure_business_unit_config, sender=BusinessUnit, dispatch_uid="bua_ensure_config")


connect_bua_signals()
