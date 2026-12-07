from django.db import migrations


def backfill_configs(apps, schema_editor):
    BusinessUnit = apps.get_model("bua", "BusinessUnit")
    BusinessUnitConfig = apps.get_model("bua", "BusinessUnitConfig")
    for bu in BusinessUnit.objects.all():
        BusinessUnitConfig.objects.get_or_create(business_unit=bu)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("bua", "0004_financialcalendar_businessunitconfig_and_more"),
    ]

    operations = [
        migrations.RunPython(backfill_configs, noop_reverse),
    ]
