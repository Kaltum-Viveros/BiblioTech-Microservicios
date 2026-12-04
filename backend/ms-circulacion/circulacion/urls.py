from django.urls import path
from circulacion.views import DevolucionView, MisSancionesView, PrestamosView, SancionPagoView, PrestamosActivosInternoView
from circulacion.views import BusquedaLectoresView

urlpatterns = [
    path("prestamos/", PrestamosView.as_view(), name="prestamos"),
    path("prestamos/<int:prestamo_id>/devolucion/", DevolucionView.as_view()),
    path("sanciones/<int:sancion_id>/pago/", SancionPagoView.as_view()),
    path("usuarios/<int:usuario_id>/sanciones/", MisSancionesView.as_view()),
    path("internal/prestamos/activos/consultar/", PrestamosActivosInternoView.as_view()),
    path(
        "prestamos/seleccion/usuarios/",
        BusquedaLectoresView.as_view(),
        name="prestamos-seleccion-usuarios",
    ),
]
