from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="foundreport",
            name="is_demo",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="lostreport",
            name="is_demo",
            field=models.BooleanField(db_index=True, default=False),
        ),
    ]
