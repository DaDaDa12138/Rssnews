from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reader", "0033_scheduled_source_languages"),
    ]

    operations = [
        migrations.AddField(
            model_name="savedsearch",
            name="cursor_story_id",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="savedsearch",
            name="baseline_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="savedsearch",
            name="last_viewed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="savedsearch",
            name="query_version",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
