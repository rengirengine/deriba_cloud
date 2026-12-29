"""Adds the roles and the activity log."""

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models

ROLES = [("viewer", "Viewer"), ("helper", "Help desk"), ("admin", "Administrator"), ("owner", "Owner")]

POLICIES = """
ALTER TABLE fleet_activity ENABLE ROW LEVEL SECURITY;
ALTER TABLE fleet_activity FORCE ROW LEVEL SECURITY;
CREATE POLICY of_company ON fleet_activity
    USING (company_id = ANY (fleet_companies())) WITH CHECK (company_id = ANY (fleet_companies()));
"""


class Migration(migrations.Migration):
    dependencies = [("fleet", "0010_unused")]

    operations = [
        migrations.AddField(
            model_name="membership",
            name="role",
            field=models.CharField(choices=ROLES, default="admin", max_length=10),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="invitation",
            name="role",
            field=models.CharField(choices=ROLES, default="helper", max_length=10),
            preserve_default=False,
        ),
        migrations.CreateModel(
            name="Activity",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("at", models.DateTimeField(default=django.utils.timezone.now)),
                ("person", models.EmailField(max_length=254)),
                ("text", models.TextField()),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="fleet.company")),
            ],
            options={
                "verbose_name_plural": "activities",
                "indexes": [models.Index(fields=["company", "at"], name="fleet_activ_company_95f68c_idx")],
            },
        ),
        migrations.RunSQL(POLICIES, migrations.RunSQL.noop),
    ]
