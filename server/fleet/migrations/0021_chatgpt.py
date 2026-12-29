"""Companies can use ChatGPT instead of Claude."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fleet", "0020_unread")]

    operations = [
        migrations.RenameField("company", "claude_key", "llm_key"),
        # All present keys belong to Claude.
        migrations.AddField(
            "company",
            "llm_service",
            models.CharField(
                choices=[("claude", "Claude"), ("chatgpt", "ChatGPT")],
                db_default="claude",
                default="claude",
                max_length=10,
            ),
        ),
    ]
