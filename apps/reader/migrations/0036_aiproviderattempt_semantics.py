from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reader", "0035_savedsearch_seen_overlap"),
    ]

    operations = [
        migrations.AddField(
            model_name="aiproviderattempt",
            name="semantic_status",
            field=models.CharField(blank=True, default="", max_length=24),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="structured",
            field=models.BooleanField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="returned_count",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="invalid_count",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="missing_count",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="finish_reason",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
    ]
