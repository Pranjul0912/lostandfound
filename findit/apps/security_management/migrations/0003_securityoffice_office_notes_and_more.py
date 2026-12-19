from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("security_management", "0002_securityoffice_operating_hours"),
    ]

    operations = [
        migrations.AddField(
            model_name="securityoffice",
            name="office_notes",
            field=models.TextField(blank=True),
        ),
        migrations.AlterField(
            model_name="securityoffice",
            name="email",
            field=models.EmailField(blank=True, max_length=254),
        ),
    ]
