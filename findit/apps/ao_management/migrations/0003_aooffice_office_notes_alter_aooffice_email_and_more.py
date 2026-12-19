from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ao_management", "0002_aooffice_operating_hours"),
    ]

    operations = [
        migrations.AddField(
            model_name="aooffice",
            name="office_notes",
            field=models.TextField(blank=True),
        ),
        migrations.AlterField(
            model_name="aooffice",
            name="email",
            field=models.EmailField(blank=True, max_length=254),
        ),
    ]
