import json
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from events.email_template import EmailTemplate
from events.management.commands.load_default_email_templates import (
    DEFAULT_TEMPLATE_NAMES,
    EMPLOYED_TEMPLATES,
    FIXTURE_PATH,
)
from events.utils.email_utils import get_mail_to_member_template_name


class LoadDefaultEmailTemplatesTest(TestCase):
    def load(self):
        call_command("load_default_email_templates", stdout=StringIO())

    def test_fixture_contains_all_default_templates(self):
        names = [t["name"] for t in json.loads(FIXTURE_PATH.read_text("utf-8"))]
        self.assertCountEqual(names, DEFAULT_TEMPLATE_NAMES + list(EMPLOYED_TEMPLATES))
        for t in json.loads(FIXTURE_PATH.read_text("utf-8")):
            self.assertTrue(t["text_template"], t["name"])

    def test_creates_missing_templates(self):
        self.load()
        names = set(EmailTemplate.objects.values_list("name", flat=True))
        self.assertTrue(set(DEFAULT_TEMPLATE_NAMES) | set(EMPLOYED_TEMPLATES) <= names)

    def test_existing_templates_are_not_changed_and_not_duplicated(self):
        EmailTemplate.objects.create(name="invoice", text_template="mein Text")
        self.load()
        self.load()
        self.assertEqual(EmailTemplate.objects.filter(name="invoice").count(), 1)
        self.assertEqual(
            EmailTemplate.objects.get(name="invoice").text_template, "mein Text"
        )
        self.assertEqual(EmailTemplate.objects.filter(name="anmeldung").count(), 1)

    def test_export_copies_base_for_missing_employed_templates(self):
        EmailTemplate.objects.create(name="invoice", text_template="Rechnung")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out.json"
            call_command(
                "load_default_email_templates",
                "--export",
                "--fixture",
                str(target),
                stdout=StringIO(),
                stderr=StringIO(),
            )
            data = {t["name"]: t for t in json.loads(target.read_text("utf-8"))}
        self.assertEqual(data["invoice_employed"]["text_template"], "Rechnung")
        self.assertNotIn("bestaetigung_employed", data)


class MemberTemplateNameTest(SimpleTestCase):
    def test_employed_gets_employed_confirmation(self):
        self.assertEqual(
            get_mail_to_member_template_name("s", "registered", employed=True),
            "bestaetigung_employed",
        )

    def test_not_employed_gets_standard_confirmation(self):
        self.assertEqual(
            get_mail_to_member_template_name("s", "registered"), "bestaetigung"
        )

    def test_waiting_list_unchanged_for_employed(self):
        self.assertEqual(
            get_mail_to_member_template_name("s", "waiting", employed=True),
            "warteliste",
        )
