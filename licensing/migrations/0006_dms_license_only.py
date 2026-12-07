from django.db import migrations


def set_dms_license_only(apps, schema_editor):
    """Service-provider products are reached via Hub licence; no per-user probe."""
    Product = apps.get_model("licensing", "Product")
    Product.objects.filter(slug="dms").update(provisioning_mode="license_only")


def revert_dms_role_api(apps, schema_editor):
    Product = apps.get_model("licensing", "Product")
    Product.objects.filter(slug="dms").update(provisioning_mode="role_api")


class Migration(migrations.Migration):

    dependencies = [
        ("licensing", "0005_license_requires_product"),
    ]

    operations = [
        migrations.RunPython(set_dms_license_only, revert_dms_role_api),
    ]
