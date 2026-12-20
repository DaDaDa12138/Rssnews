from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("reader", "0036_aiproviderattempt_semantics"),
    ]

    operations = [
        migrations.AddField(
            model_name="aidigest",
            name="parent",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="repairs", to="reader.aidigest",
            ),
        ),
        migrations.AddField(
            model_name="aidigest",
            name="revision",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddField(
            model_name="aidigest",
            name="repair_key",
            field=models.CharField(blank=True, default="", max_length=80),
        ),
        migrations.AddConstraint(
            model_name="aidigest",
            constraint=models.UniqueConstraint(
                condition=Q(parent__isnull=False) & ~Q(repair_key=""),
                fields=("parent", "repair_key"),
                name="reader_aidigest_unique_repair",
            ),
        ),
    ]
