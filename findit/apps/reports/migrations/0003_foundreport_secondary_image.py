import apps.accounts.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0002_foundreport_is_demo_lostreport_is_demo"),
    ]

    operations = [
        migrations.AddField(
            model_name="foundreport",
            name="secondary_image",
            field=models.ImageField(
                blank=True,
                null=True,
                upload_to="reports/found/",
                validators=[apps.accounts.validators.validate_uploaded_image],
            ),
        ),
    ]
