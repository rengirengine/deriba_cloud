from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("fleet", "0017_open_payment")]

    operations = [
        migrations.RemoveField(model_name="company", name="credit_microdollars"),
        migrations.DeleteModel(name="FreeCost"),
    ]
