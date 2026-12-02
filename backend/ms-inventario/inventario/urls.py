"""Rutas administrativas de Inventario."""

from django.urls import path

from inventario.presentation.ejemplares_views import (
    EjemplarDetailView,
    EjemplaresListCreateView,
)

urlpatterns = [
    path("ejemplares/", EjemplaresListCreateView.as_view(), name="ejemplares-list-create"),
    path("ejemplares/<int:ejemplar_id>/", EjemplarDetailView.as_view(), name="ejemplares-detail"),
]
