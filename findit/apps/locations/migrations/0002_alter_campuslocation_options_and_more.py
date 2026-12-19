from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("locations", "0001_initial"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="campuslocation",
            options={
                "ordering": [
                    "campus__name",
                    "location_type",
                    "building_name",
                    "floor_label",
                    "room_or_area",
                ]
            },
        ),
        migrations.AddField(
            model_name="campuslocation",
            name="zone_name",
            field=models.CharField(
                blank=True,
                help_text="Campus area or zone configured by administrators.",
                max_length=120,
            ),
        ),
        migrations.AlterField(
            model_name="campuslocation",
            name="location_type",
            field=models.CharField(
                choices=[
                    ("ACADEMIC", "Academic Building"),
                    ("LIBRARY", "Library"),
                    ("HOSTEL", "Hostel / Residence"),
                    ("CAFETERIA", "Cafeteria / Dining"),
                    ("SPORTS", "Sports Facility"),
                    ("PARKING", "Parking Area / Gate"),
                    ("ADMINISTRATIVE", "Administrative Area"),
                    ("COMMON", "Common Area"),
                    ("AUDITORIUM", "Auditorium / Hall"),
                    ("OTHER", "Other Identifiable Location"),
                ],
                default="ACADEMIC",
                max_length=20,
            ),
        ),
    ]
