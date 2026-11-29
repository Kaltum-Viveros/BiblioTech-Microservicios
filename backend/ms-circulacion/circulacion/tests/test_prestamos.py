from unittest.mock import patch

from django.test import TestCase

from circulacion.models import Prestamo


class PrestamosTests(TestCase):
    @patch("circulacion.services.obtener_ejemplar", return_value={"estado": "ACTIVO", "disponible": True})
    @patch("circulacion.services.obtener_usuario", return_value={"rol": "ESTUDIANTE"})
    def test_registra_prestamo_con_referencias_remotas(self, usuario, ejemplar):
        response = self.client.post("/api/prestamos/", {"usuario_id": 7, "ejemplar_id": 9}, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Prestamo.objects.get().usuario_id, 7)
        self.assertEqual(Prestamo.objects.get().ejemplar_id, 9)
