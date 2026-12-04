from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient
from circulacion.clients.identidad_client import RolRemoto, UsuarioRemoto
from django.utils import timezone

from circulacion.models import Prestamo, Sancion


class SancionesTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(UsuarioRemoto(1, "Bibliotecario", "bib@example.org", RolRemoto(1, "Bibliotecario", 0)))

    def test_pago_es_unico_y_consulta_es_por_usuario(self):
        hoy = timezone.localdate()
        prestamo = Prestamo.objects.create(usuario_id=3, ejemplar_id=5, fecha_prestamo=hoy - timedelta(days=2), fecha_limite=hoy)
        sancion = Sancion.objects.create(prestamo=prestamo, tipo="ECONOMICA", monto=Decimal("5.00"))
        respuesta = self.client.post(f"/api/sanciones/{sancion.sancion_id}/pago/")
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(self.client.get("/api/usuarios/3/sanciones/").status_code, 200)
        self.assertEqual(self.client.post(f"/api/sanciones/{sancion.sancion_id}/pago/").status_code, 409)
