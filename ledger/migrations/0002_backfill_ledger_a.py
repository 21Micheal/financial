from django.db import migrations


def backfill_ledger_a_for_existing_units(apps, schema_editor):
    BusinessUnit = apps.get_model("bua", "BusinessUnit")
    LedgerBook = apps.get_model("ledger", "LedgerBook")
    LedgerSetup = apps.get_model("ledger", "LedgerSetup")

    for bu in BusinessUnit.objects.select_related("domain", "domain__organization").all():
        LedgerBook.objects.get_or_create(
            business_unit=bu,
            ledger_code="A",
            defaults={
                "organization": bu.domain.organization,
                "domain": bu.domain,
                "ledger_name": "Actual Financial Ledger",
                "ledger_type": "ACTUAL",
                "description": "Primary Actual financial ledger automatically created with the Business Unit.",
                "status": "ACTIVE",
            },
        )
        LedgerSetup.objects.get_or_create(
            business_unit=bu,
            ledger_book=None,
            defaults={
                "organization": bu.domain.organization,
                "domain": bu.domain,
                "is_configured": False,
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0001_initial"),
        ("bua", "0016_businessunitconfig_expected_revenue_ledger_book_and_more"),
    ]

    operations = [
        migrations.RunPython(backfill_ledger_a_for_existing_units, migrations.RunPython.noop),
    ]
