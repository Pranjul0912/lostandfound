from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("security_management", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="securityoffice",
            name="operating_hours",
            field=models.CharField(blank=True, max_length=160),
        ),
    ]
