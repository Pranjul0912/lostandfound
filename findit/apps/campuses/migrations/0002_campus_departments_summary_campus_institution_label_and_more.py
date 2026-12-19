from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("campuses", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="campus",
            name="departments_summary",
            field=models.CharField(
                blank=True,
                help_text="Configured campus academic areas or schools (entered by Admin).",
                max_length=255,
            ),
        ),
        migrations.AddField(
            model_name="campus",
            name="institution_label",
            field=models.CharField(
                blank=True,
                default="Lovely Professional University (LPU)",
                help_text="Institutional name displayed across campus portals.",
                max_length=150,
            ),
        ),
        migrations.AddField(
            model_name="campus",
            name="service_hours",
            field=models.CharField(
                blank=True,
                help_text="Configured by campus administrators (leave blank until confirmed).",
                max_length=160,
            ),
        ),
    ]
