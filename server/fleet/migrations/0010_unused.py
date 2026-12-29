from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fleet", "0009_ends_of_repairs")]

    operations = [
        migrations.DeleteModel(name="Question"),
        migrations.RemoveField(model_name="message", name="sent_at"),
        migrations.AlterField(
            model_name="card",
            name="kind",
            field=models.CharField(
                choices=[
                    ("problem", "Problem"),
                    ("offline", "Offline"),
                    ("silent", "Silent"),
                    ("name_place", "Name Place"),
                    ("new_macs", "New Macs"),
                    ("alone", "Alone"),
                ],
                max_length=20,
            ),
        ),
    ]
