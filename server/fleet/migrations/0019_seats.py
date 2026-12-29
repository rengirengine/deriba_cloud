"""Companies pay for seats, and the four plans no longer exist."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fleet", "0018_own_key_only")]

    operations = [
        migrations.RemoveField("subscription", "plan"),
        migrations.RemoveField("subscription", "period"),
        # Nobody has paid yet, so the table is empty.
        migrations.AddField("subscription", "seats", models.PositiveIntegerField(db_default=0)),
    ]
