"""New AI configurations start disabled.

The environment fallback already defaulted to off, but a freshly created database
row defaulted to on, so filling in a base URL silently started sending article
text to that endpoint. Existing rows keep their stored value: changing them would
turn off an endpoint the operator configured on purpose.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("reader", "0018_storysummary_fingerprint"),
    ]

    operations = [
        migrations.AlterField(
            model_name="aisettings",
            name="enabled",
            field=models.BooleanField(default=False),
        ),
    ]
