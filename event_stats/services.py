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

# filter value for "cancelled, but no reason entered (yet)"
NO_REASON = "none"
CANCEL_REASON_LABELS = dict(Event.CANCEL_REASON_CHOICES)


def cancel_reason_options():
    """(value, label) pairs for the dashboard filter."""
    return list(Event.CANCEL_REASON_CHOICES) + [(NO_REASON, "ohne Angabe")]


def _filter_cancel_reason(qs, reason):
    if not reason:
        return qs
    if reason == NO_REASON:
        return qs.filter(cancel_reason="")
    return qs.filter(cancel_reason=reason)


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
        "cancel_reason": event.cancel_reason,
        "cancel_reason_display": event.get_cancel_reason_display() if event.cancel_reason else "",
        "cancel_other_reason": event.cancel_other_reason,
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

    def cancelled_events(self, year=None, reason=None):
        qs = (
            self._events(year)
            .filter(status=CANCELLED_EVENT_STATUS)
            .order_by("-first_day", "name")
        )
        qs = _filter_cancel_reason(qs, reason)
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

    def summary_by_cancel_reason(self, year=None):
        """Number of cancelled events per reason (incl. 'ohne Angabe')."""
        qs = Event.objects.filter(status=CANCELLED_EVENT_STATUS)
        if year:
            qs = qs.filter(first_day__year=year)
        counts = dict(
            qs.values_list("cancel_reason").annotate(n=Count("id")).order_by()
        )
        total = sum(counts.values())
        rows = []
        for value, label in cancel_reason_options():
            n = counts.get("" if value == NO_REASON else value, 0)
            rows.append(
                {
                    "value": value,
                    "label": label,
                    "num_events": n,
                    "share": round(100 * n / total) if total else 0,
                }
            )
        max_n = max((r["num_events"] for r in rows), default=0)
        for r in rows:
            r["bar"] = round(100 * r["num_events"] / max_n) if max_n else 0
        return rows

    @staticmethod
    def kpis(upcoming, not_cancelled, cancelled, all_cancelled_count=None):
        """
        `cancelled` may be filtered by reason; the rate is always measured
        against all events of the period (held + all cancelled).
        """
        if all_cancelled_count is None:
            all_cancelled_count = len(cancelled)
        upcoming_registered = sum(e["num_registered"] for e in upcoming)
        upcoming_capacity = sum(e["capacity"] or 0 for e in upcoming)
        total = len(not_cancelled) + all_cancelled_count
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

    def dashboard_context(self, year=None, cancel_reason=None):
        upcoming = self.upcoming_events()
        not_cancelled = self.not_cancelled_events(year)
        # the cancel-reason filter applies to the cancelled list + tile only
        cancelled = self.cancelled_events(year, reason=cancel_reason)
        by_cancel_reason = self.summary_by_cancel_reason(year)
        all_cancelled_count = sum(r["num_events"] for r in by_cancel_reason)
        return {
            "kpis": self.kpis(upcoming, not_cancelled, cancelled, all_cancelled_count),
            "upcoming_events": upcoming,
            "not_cancelled_events": not_cancelled,
            "cancelled_events": cancelled,
            "by_year": self.summary_by_year(),
            "by_category": self.summary_by_category(year),
            "by_cancel_reason": by_cancel_reason,
            "cancel_reason_options": cancel_reason_options(),
            "year_list": self.year_list(),
        }
