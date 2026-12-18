from django.urls import path
from core.views import AdminDashboardSummaryAPIView, HealthCheckAPIView

app_name = "core"

urlpatterns = [
    path("health/", HealthCheckAPIView.as_view(), name="health-check"),
    path(
        "admin/dashboard/summary/",
        AdminDashboardSummaryAPIView.as_view(),
        name="admin-dashboard-summary",
    ),
]
