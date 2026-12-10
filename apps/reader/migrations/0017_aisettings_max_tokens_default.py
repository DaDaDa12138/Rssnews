"""Give reasoning models room for their thinking.

The old default of 400 was sized for the answer alone. A reasoning model spends it on
reasoning tokens first and stops with an empty content field, so existing rows that
still carry the old default are raised to the new one; anything else is left alone.
"""

from django.db import migrations, models


OLD_DEFAULT = 400
NEW_DEFAULT = 1500


def raise_the_old_default(apps, schema_editor):
    AISettings = apps.get_model("reader", "AISettings")
    AISettings.objects.filter(max_tokens=OLD_DEFAULT).update(max_tokens=NEW_DEFAULT)


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    # Data migration raises the old 400 default to 1500; reversing it would undo a fix,
    # so the reverse is deliberately a no-op. Re-running forward is idempotent.
    ALLOW_IRREVERSIBLE = True

    dependencies = [
        ("reader", "0016_aidigest_status"),
    ]

    operations = [
        migrations.AlterField(
            model_name="aisettings",
            name="max_tokens",
            field=models.IntegerField(default=NEW_DEFAULT),
        ),
        migrations.RunPython(raise_the_old_default, noop),
    ]
