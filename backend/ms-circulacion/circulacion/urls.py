from django.urls import path
from circulacion.views import DevolucionView, PrestamosView

urlpatterns = [
    path("prestamos/", PrestamosView.as_view(), name="prestamos"),
    path("prestamos/<int:prestamo_id>/devolucion/", DevolucionView.as_view()),
]
