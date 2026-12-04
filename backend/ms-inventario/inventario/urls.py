"""Rutas administrativas e internas de Inventario."""

from django.urls import path

from inventario.presentation.ejemplares_views import (
    EjemplarDetailView,
    EjemplaresListCreateView,
)
from inventario.presentation.internal_views import (
    ConsultarExistenciasInternoView,
    EjemplarInternoView,
    FichaEjemplarInternaView,
    ResolverEjemplaresInternoView,
)

urlpatterns = [
    path("internal/ejemplares/resolver/", ResolverEjemplaresInternoView.as_view()),
    path("internal/ejemplares/<int:ejemplar_id>/ficha/", FichaEjemplarInternaView.as_view()),
    path("ejemplares/", EjemplaresListCreateView.as_view(), name="ejemplares-list-create"),
    path("ejemplares/<int:ejemplar_id>/", EjemplarDetailView.as_view(), name="ejemplares-detail"),
    path("internal/ejemplares/<int:ejemplar_id>/", EjemplarInternoView.as_view(), name="internal-ejemplares-detail"),
    path("internal/existencias/consultar/", ConsultarExistenciasInternoView.as_view(), name="internal-existencias-consultar"),
]
