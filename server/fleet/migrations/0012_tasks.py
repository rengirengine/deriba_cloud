"""The tasks for Claude Code and Codex on a Mac."""

import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

POLICIES = """
ALTER TABLE fleet_task ENABLE ROW LEVEL SECURITY;
ALTER TABLE fleet_task FORCE ROW LEVEL SECURITY;
CREATE POLICY of_company ON fleet_task
    USING (company_id = ANY (fleet_companies())) WITH CHECK (company_id = ANY (fleet_companies()));
"""


class Migration(migrations.Migration):
    dependencies = [("fleet", "0011_roles")]

    operations = [
        migrations.AddField("mac", "agents", models.CharField(blank=True, max_length=20)),
        migrations.AddField("mac", "agent_level", models.CharField(blank=True, max_length=10)),
        migrations.AddField("mac", "agents_seen_at", models.DateTimeField(blank=True, null=True)),
        migrations.CreateModel(
            name="Task",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, primary_key=True, serialize=False)),
                ("agent", models.CharField(choices=[("claude", "Claude Code"), ("codex", "Codex")], max_length=10)),
                ("text", models.TextField(blank=True)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("waiting", "Waiting"),
                            ("running", "Running"),
                            ("done", "Done"),
                            ("failed", "Failed"),
                            ("refused", "Refused"),
                            ("stopped", "Stopped"),
                        ],
                        default="waiting",
                        max_length=10,
                    ),
                ),
                ("asked_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("account", models.CharField(blank=True, max_length=100)),
                ("seen_at", models.DateTimeField(blank=True, null=True)),
                ("stopped_at", models.DateTimeField(blank=True, null=True)),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                ("answer", models.TextField(blank=True)),
                ("proposal", models.TextField(blank=True)),
                ("reason", models.CharField(blank=True, max_length=40)),
                (
                    "asked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="fleet.company")),
                ("mac", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="fleet.mac")),
                (
                    "of",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="changes",
                        to="fleet.task",
                    ),
                ),
            ],
            options={"indexes": [models.Index(fields=["mac", "asked_at"], name="fleet_task_mac_id_868370_idx")]},
        ),
        migrations.RunSQL(POLICIES, migrations.RunSQL.noop),
    ]
