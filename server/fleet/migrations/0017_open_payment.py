"""A company has only one open payment, so nobody pays for two plans."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fleet", "0016_rows_of_a_mac")]

    operations = [
        migrations.AddField("company", "open_payment", models.CharField(blank=True, db_default="", max_length=60)),
    ]
