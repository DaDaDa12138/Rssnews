"""Track when a background digest was claimed.

Celery runs with ACKS_LATE, so a redelivery can reach a row another worker is
already processing. The timestamp lets run_digest tell "in progress" from
"worker died" without paying for the same digest twice.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("reader", "0019_aisettings_enabled_default"),
    ]

    operations = [
        migrations.AddField(
            model_name="aidigest",
            name="started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
