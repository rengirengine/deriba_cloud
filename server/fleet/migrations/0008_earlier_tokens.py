from django.db import migrations, models

# A Mac also finds its row with the token that was valid before another computer replaced it. An empty text is
# not proof.
PROOF = "current_setting('deriba.proof', true)"
BEFORE = f"ALTER POLICY before_company ON fleet_mac USING (token_digest = {PROOF})"
AFTER = (
    f"ALTER POLICY before_company ON fleet_mac USING "
    f"(token_digest = {PROOF} OR (earlier_token_digest <> '' AND earlier_token_digest = {PROOF}))"
)


class Migration(migrations.Migration):
    dependencies = [("fleet", "0007_moved_offices")]

    operations = [
        migrations.AddField(
            model_name="mac",
            name="earlier_token_digest",
            field=models.CharField(blank=True, db_index=True, default="", max_length=64),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="mac",
            name="token_replaced_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="cost",
            name="reserved_microdollars",
            field=models.BigIntegerField(default=0),
        ),
        migrations.RunSQL(AFTER, BEFORE),
    ]
