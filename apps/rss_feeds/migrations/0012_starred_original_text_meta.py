from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("rss_feeds", "0011_route_profile_protect"),
    ]

    operations = [
        migrations.AddField(
            model_name="mstarredstory",
            name="original_text_meta",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
