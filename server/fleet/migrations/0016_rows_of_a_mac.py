"""How much a Mac sent on a day, because one Mac must not fill the database."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fleet", "0015_agents_in_profile")]

    operations = [
        migrations.AddField("mac", "rows_day", models.DateField(blank=True, null=True)),
        migrations.AddField("mac", "rows_today", models.PositiveIntegerField(db_default=0, default=0)),
    ]
