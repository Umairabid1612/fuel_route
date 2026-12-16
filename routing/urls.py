from django.urls import path

from routing.views import HealthView, OptimizeRouteView, SharedTripView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("api/v1/routes/optimize/", OptimizeRouteView.as_view(), name="optimize-route"),
    path("api/v1/routes/plans/<str:token>/", SharedTripView.as_view(), name="shared-trip"),
]