from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("campuses", "0002_campus_departments_summary_campus_institution_label_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="campus",
            name="support_notice",
            field=models.TextField(
                blank=True,
                help_text="Optional campus guidance or operating instructions configured by Admin.",
            ),
        ),
        migrations.AlterField(
            model_name="campus",
            name="contact_email",
            field=models.EmailField(blank=True, max_length=254),
        ),
    ]
