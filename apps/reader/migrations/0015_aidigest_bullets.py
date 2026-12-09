from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reader", "0014_aidigest"),
    ]

    operations = [
        migrations.AddField(
            model_name="aidigest",
            name="bullets",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
