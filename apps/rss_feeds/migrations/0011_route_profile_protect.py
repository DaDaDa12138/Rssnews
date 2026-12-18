import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("rss_feeds", "0010_r30_route_profiles_text_meta"),
    ]

    operations = [
        migrations.AlterField(
            model_name="feed",
            name="route_profile",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="feeds",
                to="rss_feeds.networkrouteprofile",
            ),
        ),
    ]
