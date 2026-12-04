from datetime import timedelta
from django.test import TestCase
from rest_framework.test import APIClient
from circulacion.clients.identidad_client import RolRemoto, UsuarioRemoto
from django.utils import timezone
from circulacion.models import Prestamo, Sancion

class DevolucionesTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(UsuarioRemoto(1, "Bibliotecario", "bib@example.org", RolRemoto(1, "Bibliotecario", 0)))

    def test_devolucion_tardia_crea_multa(self):
        hoy = timezone.localdate()
        prestamo = Prestamo.objects.create(usuario_id=1, ejemplar_id=1, fecha_prestamo=hoy - timedelta(days=35), fecha_limite=hoy - timedelta(days=5))
        response = self.client.post(f"/api/prestamos/{prestamo.prestamo_id}/devolucion/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Sancion.objects.get().monto, 25)
