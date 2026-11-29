"""
Aggregated event statistics.

PRIVACY: this module must only ever return aggregate numbers (counts, rates)
and event metadata. Never select or return EventMember fields (names, emails,
addresses, ...). All member access goes through Count() annotations.
"""

from datetime import date

from django.db.models import Count, Q
from django.db.models.functions import ExtractYear

from events.models import Event

# Member statuses that count as a (valid) registration.
# "absent" = registered but did not show up -> still a registration.
REGISTERED_STATUSES = ("registered", "attending", "done", "absent")
CANCELLED_EVENT_STATUS = "cancel"


def _member_counts(prefix="members"):
    """Count annotations per member status, usable on Event querysets."""
    return {
        "num_registered": Count(
            prefix, filter=Q(**{f"{prefix}__attend_status__in": REGISTERED_STATUSES})
        ),
        "num_waiting": Count(prefix, filter=Q(**{f"{prefix}__attend_status": "waiting"})),
        "num_member_cancelled": Count(
            prefix, filter=Q(**{f"{prefix}__attend_status": "cancelled"})
        ),
    }


def _occupancy(registered, capacity):
    if not capacity:
        return None
    return round(100 * registered / capacity)


def _event_row(event):
    """Plain dict with event metadata and counts only (no member data)."""
    occupancy = _occupancy(event.num_registered, event.capacity)
    return {
        "id": event.id,
        "name": event.name,
        "first_day": event.first_day,
        "last_day": event.last_day,
        "category": str(event.category),
        "eventformat": str(event.eventformat),
        "status": event.status,
        "status_display": event.get_status_display(),
        "pub_status": event.pub_status,
        "capacity": event.capacity,
        "num_registered": event.num_registered,
        "num_waiting": event.num_waiting,
        "num_member_cancelled": event.num_member_cancelled,
        "free_places": max((event.capacity or 0) - event.num_registered, 0),
        "occupancy": occupancy,
        # capped value for drawing the bar (labels show the real value)
        "occupancy_bar": min(occupancy, 100) if occupancy is not None else 0,
    }


class EventStatsService:
    def __init__(self, today=None):
        self.today = today or date.today()

    # -- base querysets -------------------------------------------------
    def _events(self, year=None):
        qs = Event.objects.select_related("category", "eventformat")
        if year:
            qs = qs.filter(first_day__year=year)
        return qs.annotate(**_member_counts())

    # -- lists ------------------------------------------------------------
    def upcoming_events(self):
        qs = (
            self._events()
            .filter(first_day__gte=self.today)
            .exclude(status=CANCELLED_EVENT_STATUS)
            .order_by("first_day", "name")
        )
        return [_event_row(e) for e in qs]

    def cancelled_events(self, year=None):
        qs = (
            self._events(year)
            .filter(status=CANCELLED_EVENT_STATUS)
            .order_by("-first_day", "name")
        )
        return [_event_row(e) for e in qs]

    def not_cancelled_events(self, year=None):
        qs = (
            self._events(year)
            .exclude(status=CANCELLED_EVENT_STATUS)
            .order_by("-first_day", "name")
        )
        return [_event_row(e) for e in qs]

    # -- aggregates -------------------------------------------------------
    def year_list(self):
        return list(
            Event.objects.filter(first_day__isnull=False)
            .annotate(year=ExtractYear("first_day"))
            .values_list("year", flat=True)
            .distinct()
            .order_by("-year")
        )

    def summary_by_year(self):
        not_cancelled = ~Q(status=CANCELLED_EVENT_STATUS)
        rows = (
            Event.objects.filter(first_day__isnull=False)
            .annotate(year=ExtractYear("first_day"))
            .values("year")
            .annotate(
                num_events=Count("id", distinct=True),
                num_cancelled=Count(
                    "id", filter=Q(status=CANCELLED_EVENT_STATUS), distinct=True
                ),
                num_registered=Count(
                    "members",
                    filter=not_cancelled
                    & Q(members__attend_status__in=REGISTERED_STATUSES),
                ),
            )
            .order_by("-year")
        )
        rows = list(rows)
        max_registered = max((r["num_registered"] for r in rows), default=0)
        for r in rows:
            r["num_held"] = r["num_events"] - r["num_cancelled"]
            r["cancel_rate"] = (
                round(100 * r["num_cancelled"] / r["num_events"]) if r["num_events"] else 0
            )
            r["avg_registered"] = (
                round(r["num_registered"] / r["num_held"], 1) if r["num_held"] else 0
            )
            r["bar"] = (
                round(100 * r["num_registered"] / max_registered) if max_registered else 0
            )
        return rows

    def summary_by_category(self, year=None):
        not_cancelled = ~Q(status=CANCELLED_EVENT_STATUS)
        qs = Event.objects.all()
        if year:
            qs = qs.filter(first_day__year=year)
        rows = list(
            qs.values("category__name", "category__title")
            .annotate(
                num_events=Count("id", distinct=True),
                num_cancelled=Count(
                    "id", filter=Q(status=CANCELLED_EVENT_STATUS), distinct=True
                ),
                num_registered=Count(
                    "members",
                    filter=not_cancelled
                    & Q(members__attend_status__in=REGISTERED_STATUSES),
                ),
            )
            .order_by("-num_registered", "category__name")
        )
        max_registered = max((r["num_registered"] for r in rows), default=0)
        for r in rows:
            r["category"] = r.pop("category__title") or r.pop("category__name")
            r.pop("category__name", None)
            r["bar"] = (
                round(100 * r["num_registered"] / max_registered) if max_registered else 0
            )
        return rows

    @staticmethod
    def kpis(upcoming, not_cancelled, cancelled):
        upcoming_registered = sum(e["num_registered"] for e in upcoming)
        upcoming_capacity = sum(e["capacity"] or 0 for e in upcoming)
        total = len(not_cancelled) + len(cancelled)
        return {
            "upcoming_count": len(upcoming),
            "upcoming_registered": upcoming_registered,
            "upcoming_waiting": sum(e["num_waiting"] for e in upcoming),
            "upcoming_occupancy": _occupancy(upcoming_registered, upcoming_capacity),
            "upcoming_full": sum(
                1 for e in upcoming if e["occupancy"] is not None and e["occupancy"] >= 100
            ),
            "held_count": len(not_cancelled),
            "held_registered": sum(e["num_registered"] for e in not_cancelled),
            "cancelled_count": len(cancelled),
            "cancel_rate": round(100 * len(cancelled) / total) if total else 0,
        }

    def dashboard_context(self, year=None):
        upcoming = self.upcoming_events()
        not_cancelled = self.not_cancelled_events(year)
        cancelled = self.cancelled_events(year)
        return {
            "kpis": self.kpis(upcoming, not_cancelled, cancelled),
            "upcoming_events": upcoming,
            "not_cancelled_events": not_cancelled,
            "cancelled_events": cancelled,
            "by_year": self.summary_by_year(),
            "by_category": self.summary_by_category(year),
            "year_list": self.year_list(),
        }
