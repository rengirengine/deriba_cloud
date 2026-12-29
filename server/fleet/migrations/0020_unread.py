"""Removes columns that nothing reads."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("fleet", "0019_seats")]

    # The previous version still writes these columns, but it has never been deployed.
    operations = [
        migrations.RemoveField("command", "reason"),
        migrations.RemoveField("cost", "answers"),
        migrations.RemoveField("hour", "minutes"),
        migrations.RemoveField("hour", "slowest_milliseconds"),
        migrations.RemoveField("problem", "where"),
        migrations.RemoveField("repair", "cause"),
    ]
