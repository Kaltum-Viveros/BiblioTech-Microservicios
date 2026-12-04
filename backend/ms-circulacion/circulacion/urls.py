from django.urls import path
from circulacion.views import DevolucionView, MisSancionesView, PrestamosView, SancionPagoView, PrestamosActivosInternoView
from circulacion.views import MisPrestamosView, MisSancionesPersonalesView, SancionDetailView, SancionesListView
from circulacion.views import BusquedaLectoresView, ElegibilidadView, PrestamosActivosDevolucionView, VerificarCambioEstadoView, PrestamosActivosUsuarioInternoView

urlpatterns = [
    path("prestamos/mios/", MisPrestamosView.as_view(), name="mis-prestamos"),
    path("sanciones/mias/", MisSancionesPersonalesView.as_view(), name="mis-sanciones"),
    path("sanciones/", SancionesListView.as_view()),
    path("sanciones/<int:sancion_id>/", SancionDetailView.as_view()),
    path("devoluciones/prestamos-activos/", PrestamosActivosDevolucionView.as_view()),
    path("prestamos/elegibilidad/", ElegibilidadView.as_view(), name="prestamos-elegibilidad"),
    path("internal/prestamos/verificar-cambio-estado/", VerificarCambioEstadoView.as_view()),
    path("prestamos/", PrestamosView.as_view(), name="prestamos"),
    path("prestamos/<int:prestamo_id>/devolucion/", DevolucionView.as_view()),
    path("sanciones/<int:sancion_id>/pago/", SancionPagoView.as_view()),
    path("usuarios/<int:usuario_id>/sanciones/", MisSancionesView.as_view()),
    path("internal/prestamos/activos/consultar/", PrestamosActivosInternoView.as_view()),
    path("internal/prestamos/activos/", PrestamosActivosUsuarioInternoView.as_view()),
    path(
        "prestamos/seleccion/usuarios/",
        BusquedaLectoresView.as_view(),
        name="prestamos-seleccion-usuarios",
    ),
]
