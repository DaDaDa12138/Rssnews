from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("reader", "0038_aiproviderattempt_r36_telemetry"),
    ]

    operations = [
        migrations.AddField(
            model_name="aiproviderattempt",
            name="semantic_detail",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
