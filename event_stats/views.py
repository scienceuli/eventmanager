from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from .services import EventStatsService, cancel_reason_options

DASHBOARD_GROUP = "dashboard"


def dashboard_group_required(view_func):
    """
    Anonymous users -> login page (with ?next=).
    Logged-in users outside the 'dashboard' group -> 404, so the page's
    existence isn't revealed.
    """

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not user.is_active or not user.groups.filter(name=DASHBOARD_GROUP).exists():
            raise Http404
        return view_func(request, *args, **kwargs)

    return wrapper


def _parse_year(value, year_list, default):
    if value == "alle":
        return None
    try:
        year = int(value)
    except (TypeError, ValueError):
        return default
    return year if year in year_list else default


@never_cache
@dashboard_group_required
def stats_dashboard(request):
    service = EventStatsService()
    year_list = service.year_list()
    default_year = service.today.year if service.today.year in year_list else None
    year = _parse_year(request.GET.get("jahr"), year_list, default_year)

    valid_reasons = {value for value, _ in cancel_reason_options()}
    reason = request.GET.get("grund") or None
    if reason not in valid_reasons:
        reason = None

    context = service.dashboard_context(year=year, cancel_reason=reason)
    context["selected_year"] = year
    context["selected_reason"] = reason
    context["selected_reason_label"] = dict(cancel_reason_options()).get(reason, "")
    context["today"] = service.today

    response = render(request, "event_stats/dashboard.html", context)
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
