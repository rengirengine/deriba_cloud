"""The plans of the companies, and the end of the alpha."""

import django.db.models.deletion
from django.db import migrations, models

POLICIES = """
ALTER TABLE fleet_subscription ENABLE ROW LEVEL SECURITY;
ALTER TABLE fleet_subscription FORCE ROW LEVEL SECURITY;
CREATE POLICY of_company ON fleet_subscription
    USING (company_id = ANY (fleet_companies())) WITH CHECK (company_id = ANY (fleet_companies()));
-- An event of Paddle names only the subscription.
CREATE POLICY before_company ON fleet_subscription FOR SELECT USING (paddle_id = current_setting('deriba.proof', true));
"""


class Migration(migrations.Migration):
    dependencies = [("fleet", "0012_tasks")]

    operations = [
        migrations.AddField("company", "above_plan_since", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("mac", "is_outside_plan", models.BooleanField(default=False, db_default=False)),
        migrations.CreateModel(
            name="AlphaEnd",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("at", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="Subscription",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("paddle_id", models.CharField(max_length=60, unique=True)),
                ("customer", models.CharField(max_length=60)),
                ("plan", models.CharField(max_length=20)),
                ("period", models.CharField(max_length=10)),
                ("status", models.CharField(max_length=20)),
                ("renews_at", models.DateTimeField(blank=True, null=True)),
                ("ends_at", models.DateTimeField(blank=True, null=True)),
                ("told_at", models.DateTimeField()),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="fleet.company")),
            ],
        ),
        migrations.RunSQL(POLICIES, migrations.RunSQL.noop),
    ]
