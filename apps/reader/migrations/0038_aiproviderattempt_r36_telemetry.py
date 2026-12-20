from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reader", "0037_aidigest_repair_revision"),
    ]

    operations = [
        migrations.AddField(
            model_name="aiproviderattempt",
            name="parent_id",
            field=models.PositiveIntegerField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="stage",
            field=models.CharField(blank=True, db_index=True, default="", max_length=24),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="batch_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="prompt_version",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="planned_count",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="sent_count",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="planned_ids_hash",
            field=models.CharField(blank=True, default="", max_length=40),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="sent_ids_hash",
            field=models.CharField(blank=True, default="", max_length=40),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="input_chars",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="output_chars",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="error_class",
            field=models.CharField(blank=True, default="", max_length=48),
        ),
        migrations.AddField(
            model_name="aiproviderattempt",
            name="reasoning_tokens",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
