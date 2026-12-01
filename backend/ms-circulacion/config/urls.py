"""Rutas de salud y API del microservicio de Circulación."""

from django.urls import include, path

from circulacion.health import health_live, health_ready

urlpatterns = [
    path("health/live/", health_live, name="health-live"),
    path("health/ready/", health_ready, name="health-ready"),
    path("api/", include("circulacion.urls")),
]
