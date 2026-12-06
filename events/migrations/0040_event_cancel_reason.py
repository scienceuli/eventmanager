from django.db import migrations, models


class Migration(migrations.Migration):
    """
    Adds cancel_reason / cancel_other_reason to Event.

    Existing rows get an empty value (= no reason). Already cancelled events
    deliberately get NO default reason -- page admins have to set it.
    """

    dependencies = [
        ("events", "0039_merge_20261122_1055"),
    ]

    operations = [
        migrations.AddField(
            model_name="event",
            name="cancel_reason",
            field=models.CharField(
                blank=True,
                choices=[
                    ("low", "Keine kostendeckende Durchführung möglich (zu geringe Teilnehmendenzahl)"),
                    ("ill", "Absage/Krankheit der Lehrperson"),
                    ("org", "Neuorganisation des Themas / der Veranstaltung"),
                    ("oth", "Anderer Grund"),
                ],
                default="",
                help_text="Nur bei abgesagten Veranstaltungen.",
                max_length=3,
                verbose_name="Absagegrund",
            ),
        ),
        migrations.AddField(
            model_name="event",
            name="cancel_other_reason",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Pflichtfeld, wenn Absagegrund = „Anderer Grund“.",
                max_length=255,
                verbose_name="Anderer Absagegrund",
            ),
        ),
    ]
