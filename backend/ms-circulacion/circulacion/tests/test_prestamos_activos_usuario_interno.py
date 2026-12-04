from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from circulacion.models import Prestamo


RUTA = "/api/internal/prestamos/activos/"
CLAVE = "clave-pruebas-internas"


@override_settings(CIRCULACION_INTERNAL_API_KEY=CLAVE)
class PrestamosActivosUsuarioInternoTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.hoy = timezone.localdate()

    def test_exige_clave_interna(self):
        self.assertEqual(self.client.get(RUTA, {"usuario_id": 1}).status_code, 403)
        self.assertEqual(
            self.client.get(RUTA, {"usuario_id": 1}, HTTP_X_INTERNAL_SERVICE_KEY="incorrecta-123456789").status_code,
            403,
        )

    def test_responde_false_sin_prestamos_activos(self):
        respuesta = self.client.get(RUTA, {"usuario_id": 1}, HTTP_X_INTERNAL_SERVICE_KEY=CLAVE)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {"tiene_prestamos_activos": False})

    def test_responde_true_para_prestamo_activo_y_false_para_devuelto(self):
        Prestamo.objects.create(
            usuario_id=1, ejemplar_id=101,
            fecha_prestamo=self.hoy - timedelta(days=3),
            fecha_limite=self.hoy + timedelta(days=20),
        )
        Prestamo.objects.create(
            usuario_id=2, ejemplar_id=102,
            fecha_prestamo=self.hoy - timedelta(days=30),
            fecha_limite=self.hoy - timedelta(days=1),
            fecha_devolucion=self.hoy,
        )
        headers = {"HTTP_X_INTERNAL_SERVICE_KEY": CLAVE}
        self.assertEqual(
            self.client.get(RUTA, {"usuario_id": 1}, **headers).json(),
            {"tiene_prestamos_activos": True},
        )
        self.assertEqual(
            self.client.get(RUTA, {"usuario_id": 2}, **headers).json(),
            {"tiene_prestamos_activos": False},
        )

    def test_rechaza_usuario_id_invalido(self):
        for params in ({}, {"usuario_id": 0}, {"usuario_id": "abc"}):
            self.assertEqual(
                self.client.get(RUTA, params, HTTP_X_INTERNAL_SERVICE_KEY=CLAVE).status_code,
                400,
            )
