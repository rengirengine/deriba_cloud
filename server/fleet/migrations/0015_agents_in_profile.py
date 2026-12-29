"""What the profile of a company allows Claude Code and Codex."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fleet", "0014_licenses")]

    operations = [
        migrations.AddField(
            "company",
            "agent_tasks",
            models.CharField(
                choices=[("never", "Never"), ("look", "Look"), ("change", "Change")],
                db_default="never",
                default="never",
                max_length=10,
            ),
        ),
        migrations.AddField("company", "agent_folder", models.CharField(blank=True, db_default="", max_length=200)),
    ]
