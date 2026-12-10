"""Add the cache fingerprint to AI story summaries.

Existing rows get an empty fingerprint, which never matches a real one, so the
first request after the upgrade regenerates the summary once and records the
model, prompt version and body it was built from.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("reader", "0017_aisettings_max_tokens_default"),
    ]

    operations = [
        migrations.AddField(
            model_name="storysummary",
            name="fingerprint",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
