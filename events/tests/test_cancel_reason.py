from datetime import date

from django import forms
from django.core.exceptions import ValidationError
from django.test import TestCase

from events.admin import EventForm
from events.models import Event, EventCategory, EventFormat


class CancelReasonBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = EventCategory.objects.create(name="cat")
        cls.eventformat = EventFormat.objects.create(name="fmt")

    def make_event(self, **kwargs):
        defaults = dict(
            name="Test",
            category=self.category,
            eventformat=self.eventformat,
            price=0,  # price>0 would require direct_payment (other rule)
            first_day=date(2026, 1, 1),
        )
        defaults.update(kwargs)
        return Event.objects.create(**defaults)


class CancelReasonTest(CancelReasonBase):
    def test_default_is_no_reason(self):
        event = self.make_event(status="cancel")
        self.assertEqual(event.cancel_reason, "")
        self.assertEqual(event.cancel_other_reason, "")
        event.clean()  # no reason is valid

    def test_other_reason_requires_text(self):
        event = self.make_event(status="cancel", cancel_reason="oth")
        with self.assertRaises(ValidationError) as cm:
            event.clean()
        self.assertIn("cancel_other_reason", cm.exception.message_dict)

    def test_other_reason_with_text_is_valid(self):
        event = self.make_event(
            status="cancel", cancel_reason="oth", cancel_other_reason="  Raum weg "
        )
        event.clean()
        self.assertEqual(event.cancel_other_reason, "Raum weg")

    def test_text_is_cleared_for_other_reasons(self):
        event = self.make_event(
            status="cancel", cancel_reason="ill", cancel_other_reason="alt"
        )
        event.clean()
        self.assertEqual(event.cancel_other_reason, "")


class CancelReasonAdminFormTest(CancelReasonBase):
    Form = forms.modelform_factory(
        Event, form=EventForm, fields=["cancel_reason", "cancel_other_reason"]
    )

    def test_reason_rejected_for_active_event(self):
        form = self.Form(data={"cancel_reason": "low"}, instance=self.make_event())
        self.assertFalse(form.is_valid())
        self.assertIn("cancel_reason", form.errors)

    def test_reason_accepted_for_cancelled_event(self):
        form = self.Form(
            data={"cancel_reason": "low"}, instance=self.make_event(status="cancel")
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_other_without_text_rejected_in_form(self):
        form = self.Form(
            data={"cancel_reason": "oth", "cancel_other_reason": ""},
            instance=self.make_event(status="cancel"),
        )
        self.assertFalse(form.is_valid())
        self.assertIn("cancel_other_reason", form.errors)

    def test_empty_reason_accepted_for_active_event(self):
        form = self.Form(data={"cancel_reason": ""}, instance=self.make_event())
        self.assertTrue(form.is_valid(), form.errors)


class CancelConfirmPageTest(CancelReasonBase):
    def setUp(self):
        from django.contrib.auth.models import User

        self.admin_user = User.objects.create_superuser("admin", "a@example.org", "pw")
        self.client.force_login(self.admin_user)
        self.event = self.make_event()
        from django.urls import reverse

        self.url = reverse("admin:confirm-cancel-event", args=[self.event.pk])

    def post(self, data):
        from django.conf import settings

        # HoneypotMiddleware rejects POSTs without its (empty) field
        return self.client.post(self.url, {settings.HONEYPOT_FIELD_NAME: "", **data})

    def test_get_shows_reason_form(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="cancel_reason"')

    def test_post_without_reason_does_not_cancel(self):
        response = self.post({})
        self.assertEqual(response.status_code, 200)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, "active")

    def test_post_other_without_text_does_not_cancel(self):
        self.post({"cancel_reason": "oth"})
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, "active")

    def test_post_with_reason_cancels(self):
        response = self.post({"cancel_reason": "ill"})
        self.assertEqual(response.status_code, 302)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, "cancel")
        self.assertEqual(self.event.cancel_reason, "ill")

    def test_post_other_with_text(self):
        self.post({"cancel_reason": "oth", "cancel_other_reason": " Raum "})
        self.event.refresh_from_db()
        self.assertEqual(self.event.cancel_reason, "oth")
        self.assertEqual(self.event.cancel_other_reason, "Raum")

    def test_reactivate_clears_reason(self):
        from django.contrib import admin
        from django.test import RequestFactory
        from events.admin import EventAdmin

        self.event.status = "cancel"
        self.event.cancel_reason = "oth"
        self.event.cancel_other_reason = "x"
        self.event.save()
        request = RequestFactory().get("/")
        request.user = self.admin_user
        EventAdmin(Event, admin.site).reactivate_event(request, self.event)
        self.event.refresh_from_db()
        self.assertEqual(
            (self.event.status, self.event.cancel_reason, self.event.cancel_other_reason),
            ("active", "", ""),
        )
