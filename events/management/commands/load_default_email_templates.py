import json
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from events.email_template import EmailTemplate

FIXTURE_PATH = (
    Path(__file__).resolve().parents[2] / "fixtures" / "default_email_templates.json"
)

# templates taken over from production
DEFAULT_TEMPLATE_NAMES = [
    "anmeldung",
    "bestaetigung",
    "confirmation",
    "invoice",
    "reminder",
    "warteliste",
    "wc_anmeldung",
    "wc_bestaetigung",
]

# new templates for employer-paid registrations (EventMember.employed /
# Order.employed); until they are edited they start as a copy of their base
EMPLOYED_TEMPLATES = {
    "bestaetigung_employed": "bestaetigung",
    "invoice_employed": "invoice",
}


class Command(BaseCommand):
    help = (
        "Create the default email templates (events.EmailTemplate) that do not "
        "exist yet, identified by name. Existing templates are never changed. "
        "With --export the fixture is (re)written from the current database."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--fixture",
            default=str(FIXTURE_PATH),
            help="Path of the JSON fixture (default: events/fixtures/default_email_templates.json)",
        )
        parser.add_argument(
            "--export",
            action="store_true",
            help="Write the default templates from the current database to the fixture "
            "instead of loading it (e.g. run on production to refresh the defaults).",
        )

    def handle(self, *args, **options):
        fixture = Path(options["fixture"])
        if options["export"]:
            self.export(fixture)
        else:
            self.load(fixture)

    def load(self, fixture):
        templates = json.loads(fixture.read_text(encoding="utf-8"))
        existing = set(EmailTemplate.objects.values_list("name", flat=True))
        created = []
        with transaction.atomic():
            for data in templates:
                if data["name"] in existing:
                    continue
                EmailTemplate.objects.create(
                    name=data["name"],
                    text_template=data.get("text_template", ""),
                    html_template=data.get("html_template", ""),
                )
                existing.add(data["name"])
                created.append(data["name"])

        if created:
            self.stdout.write(
                self.style.SUCCESS(f"Created email templates: {', '.join(created)}")
            )
        else:
            self.stdout.write("All default email templates already exist.")

    def export(self, fixture):
        def as_dict(template):
            return {
                "name": template.name,
                "text_template": template.text_template,
                "html_template": template.html_template,
            }

        by_name = {
            t.name: t
            for t in EmailTemplate.objects.filter(
                name__in=DEFAULT_TEMPLATE_NAMES + list(EMPLOYED_TEMPLATES)
            ).order_by("pk")
        }
        missing = [name for name in DEFAULT_TEMPLATE_NAMES if name not in by_name]
        if missing:
            self.stderr.write(
                self.style.WARNING(f"Not found in database: {', '.join(missing)}")
            )

        data = [as_dict(by_name[name]) for name in DEFAULT_TEMPLATE_NAMES if name in by_name]
        for name, base in EMPLOYED_TEMPLATES.items():
            if name in by_name:
                data.append(as_dict(by_name[name]))
            elif base in by_name:
                data.append({**as_dict(by_name[base]), "name": name})

        fixture.parent.mkdir(parents=True, exist_ok=True)
        fixture.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        self.stdout.write(
            self.style.SUCCESS(f"Exported {len(data)} email templates to {fixture}")
        )
