from django.urls import path

from .views import stats_dashboard

app_name = "event_stats"

urlpatterns = [
    path("", stats_dashboard, name="dashboard"),
]
