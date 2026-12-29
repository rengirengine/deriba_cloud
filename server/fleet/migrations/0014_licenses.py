"""Personal licenses. They do not belong to a company, so access requires the payment ID or the address of the
buyer."""

import uuid

from django.db import migrations, models

POLICIES = """
ALTER TABLE fleet_license ENABLE ROW LEVEL SECURITY;
ALTER TABLE fleet_license FORCE ROW LEVEL SECURITY;
CREATE POLICY of_buyer ON fleet_license
    USING (NULLIF(current_setting('deriba.proof', true), '') IN (payment, email))
    WITH CHECK (NULLIF(current_setting('deriba.proof', true), '') IN (payment, email));
"""


class Migration(migrations.Migration):
    dependencies = [("fleet", "0013_plans")]

    operations = [
        migrations.CreateModel(
            name="License",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, primary_key=True, serialize=False)),
                ("payment", models.CharField(max_length=60, unique=True)),
                ("email", models.EmailField(blank=True, max_length=320)),
                ("issued", models.DateField()),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                ("refunded_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.RunSQL(POLICIES, migrations.RunSQL.noop),
    ]
