from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from events.models import Event, EventCategory, EventFormat, EventMember
from event_stats.services import EventStatsService

TODAY = date.today()


class EventStatsTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = EventCategory.objects.create(name="seminare", title="Seminare")
        cls.eventformat = EventFormat.objects.create(name="online")

        def make_event(name, first_day, status="active", capacity=10):
            return Event.objects.create(
                name=name,
                category=cls.category,
                eventformat=cls.eventformat,
                first_day=first_day,
                status=status,
                capacity=capacity,
                price="100.00",
            )

        cls.upcoming = make_event("Zukunft", TODAY + timedelta(days=30), capacity=4)
        cls.past = make_event("Vergangen", TODAY - timedelta(days=30))
        cls.cancelled = make_event("Abgesagt", TODAY + timedelta(days=10), status="cancel")
        cls.postponed = make_event("Verschoben", TODAY + timedelta(days=60), status="deleted")

        def add(event, status, n, prefix):
            for i in range(n):
                EventMember.objects.create(
                    event=event,
                    firstname=f"{prefix}Vorname{i}",
                    lastname=f"{prefix}Nachname{i}",
                    email=f"{prefix.lower()}{i}@secret-example.org",
                    attend_status=status,
                )

        add(cls.upcoming, "registered", 3, "Up")
        add(cls.upcoming, "waiting", 2, "UpW")
        add(cls.upcoming, "cancelled", 1, "UpC")
        add(cls.past, "done", 5, "Past")
        add(cls.past, "absent", 1, "PastA")
        add(cls.cancelled, "registered", 2, "Canc")

        cls.group = Group.objects.create(name="dashboard")
        cls.allowed = User.objects.create_user("allowed", password="pw")
        cls.allowed.groups.add(cls.group)
        cls.other = User.objects.create_user("other", password="pw")
        cls.staff = User.objects.create_user("staff", password="pw", is_staff=True)


class ServiceTest(EventStatsTestBase):
    def setUp(self):
        self.service = EventStatsService(today=TODAY)

    def test_upcoming_excludes_cancelled_and_past(self):
        names = [e["name"] for e in self.service.upcoming_events()]
        self.assertEqual(names, ["Zukunft", "Verschoben"])

    def test_member_counts(self):
        row = next(e for e in self.service.upcoming_events() if e["name"] == "Zukunft")
        self.assertEqual(row["num_registered"], 3)
        self.assertEqual(row["num_waiting"], 2)
        self.assertEqual(row["num_member_cancelled"], 1)
        self.assertEqual(row["free_places"], 1)
        self.assertEqual(row["occupancy"], 75)

    def test_done_and_absent_count_as_registered(self):
        row = next(e for e in self.service.not_cancelled_events() if e["name"] == "Vergangen")
        self.assertEqual(row["num_registered"], 6)

    def test_cancelled_events(self):
        rows = self.service.cancelled_events()
        self.assertEqual([e["name"] for e in rows], ["Abgesagt"])
        self.assertEqual(rows[0]["num_registered"], 2)

    def test_not_cancelled_events(self):
        names = {e["name"] for e in self.service.not_cancelled_events()}
        self.assertEqual(names, {"Zukunft", "Vergangen", "Verschoben"})

    def test_year_summary_ignores_registrations_of_cancelled_events(self):
        rows = self.service.summary_by_year()
        self.assertEqual(sum(r["num_events"] for r in rows), 4)
        self.assertEqual(sum(r["num_cancelled"] for r in rows), 1)
        self.assertEqual(sum(r["num_registered"] for r in rows), 3 + 6)

    def test_category_summary(self):
        rows = self.service.summary_by_category()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["category"], "Seminare")
        self.assertEqual(rows[0]["num_events"], 4)
        self.assertEqual(rows[0]["num_registered"], 9)

    def test_rows_contain_no_member_fields(self):
        ctx = self.service.dashboard_context()
        forbidden = {"email", "firstname", "lastname", "phone", "members", "member"}
        for key in ("upcoming_events", "not_cancelled_events", "cancelled_events"):
            for row in ctx[key]:
                self.assertFalse(forbidden & set(row), row.keys())


class AccessTest(EventStatsTestBase):
    url = reverse("event_stats:dashboard")

    def test_url_resolves(self):
        self.assertTrue(self.url.startswith("/"))

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response.url)

    def test_user_without_group_gets_404(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_staff_without_group_gets_404(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_group_member_sees_dashboard(self):
        self.client.force_login(self.allowed)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Veranstaltungsstatistik")
        self.assertContains(response, "Zukunft")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")

    def test_page_contains_no_member_data(self):
        self.client.force_login(self.allowed)
        for year in ("alle", str(TODAY.year)):
            content = self.client.get(self.url, {"jahr": year}).content.decode()
            self.assertNotIn("secret-example.org", content)
            self.assertNotIn("Nachname", content)
            self.assertNotIn("Vorname0", content)

    def test_invalid_year_falls_back(self):
        self.client.force_login(self.allowed)
        self.assertEqual(self.client.get(self.url, {"jahr": "xyz"}).status_code, 200)


class CancelReasonDashboardTest(EventStatsTestBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # "Abgesagt" (from base) has no reason -> "ohne Angabe"
        def cancelled(name, reason, other=""):
            return Event.objects.create(
                name=name,
                category=cls.category,
                eventformat=cls.eventformat,
                first_day=TODAY + timedelta(days=5),
                status="cancel",
                cancel_reason=reason,
                cancel_other_reason=other,
                price="100.00",
            )

        cancelled("Zu wenige 1", "low")
        cancelled("Zu wenige 2", "low")
        cancelled("Sonstwas", "oth", "Raum nicht verfügbar")

    def setUp(self):
        self.service = EventStatsService(today=TODAY)

    def test_filter_by_reason(self):
        names = {e["name"] for e in self.service.cancelled_events(reason="low")}
        self.assertEqual(names, {"Zu wenige 1", "Zu wenige 2"})

    def test_filter_without_reason(self):
        names = [e["name"] for e in self.service.cancelled_events(reason="none")]
        self.assertEqual(names, ["Abgesagt"])

    def test_summary_by_reason(self):
        rows = {r["value"]: r["num_events"] for r in self.service.summary_by_cancel_reason()}
        self.assertEqual(rows, {"low": 2, "ill": 0, "org": 0, "oth": 1, "none": 1})

    def test_cancel_rate_uses_all_events_as_base(self):
        ctx = self.service.dashboard_context(cancel_reason="low")
        # 3 held + 4 cancelled = 7 events, 2 of them cancelled for "low"
        self.assertEqual(ctx["kpis"]["cancelled_count"], 2)
        self.assertEqual(ctx["kpis"]["cancel_rate"], round(100 * 2 / 7))

    def test_view_filter_and_invalid_reason(self):
        self.client.force_login(self.allowed)
        url = reverse("event_stats:dashboard")
        response = self.client.get(url, {"jahr": "alle", "grund": "oth"})
        self.assertContains(response, "Raum nicht verfügbar")
        self.assertNotContains(response, "Zu wenige 1")
        response = self.client.get(url, {"jahr": "alle", "grund": "bogus"})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["selected_reason"])
        self.assertContains(response, "Zu wenige 1")
