from django.db import migrations
from django.utils import timezone


def provision_domains(apps, schema_editor):
    ClientOrganization = apps.get_model("licensing", "ClientOrganization")
    Domain = apps.get_model("bua", "Domain")
    now = timezone.now()
    for org in ClientOrganization.objects.all():
        Domain.objects.get_or_create(
            organization=org,
            defaults={
                "code": "DOMAIN",
                "name": f"{org.name} Domain",
                "connection_status": "ONLINE",
                "ssc_connectivity_status": "NOT_CONFIGURED",
                "language_code": "en-GB",
                "language_description": "English",
                "last_action_code": "PROVISION",
                "last_action_at": now,
                "last_action_comment": "Auto-provisioned root Domain for organization",
            },
        )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("bua", "0001_initial"),
        ("licensing", "0006_dms_license_only"),
    ]

    operations = [
        migrations.RunPython(provision_domains, noop_reverse),
    ]
