from django.urls import path, re_path

from . import views

urlpatterns = [
    path("health", views.HealthView.as_view()),
    path("geocode", views.GeocodeView.as_view()),
    path("reverse", views.ReverseView.as_view()),
    path("plan", views.PlanView.as_view()),
    path("heatmap", views.HeatmapView.as_view()),
    re_path(r"^.*$", views.not_found),
]
