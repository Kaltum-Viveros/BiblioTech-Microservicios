from django.urls import path
from circulacion.views import PrestamosView

urlpatterns = [path("prestamos/", PrestamosView.as_view(), name="prestamos")]
