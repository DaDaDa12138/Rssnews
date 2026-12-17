from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reader", "0034_savedsearch_topic_state"),
    ]

    operations = [
        migrations.AddField(
            model_name="savedsearch",
            name="seen_overlap",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
