import json
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from identidad.clients.circulacion_client import (
    CirculacionNoDisponibleError,
    CirculacionPrestamosClient,
)


class CirculacionPrestamosClientTests(SimpleTestCase):
    def setUp(self):
        self.cliente = CirculacionPrestamosClient(
            base_url="http://ms-circulacion:8000/api",
            api_key="clave-interna-de-pruebas-123",
        )

    @patch("identidad.clients.circulacion_client.urlopen")
    def test_consulta_ruta_credencial_y_contrato(self, abrir):
        respuesta = MagicMock(status=200)
        respuesta.read.return_value = json.dumps({"tiene_prestamos_activos": False}).encode()
        abrir.return_value.__enter__.return_value = respuesta
        self.assertIs(self.cliente.tiene_prestamos_activos(7), False)
        solicitud = abrir.call_args.args[0]
        self.assertEqual(
            solicitud.full_url,
            "http://ms-circulacion:8000/api/internal/prestamos/activos/?usuario_id=7",
        )
        self.assertEqual(solicitud.get_method(), "GET")
        self.assertEqual(
            solicitud.get_header("X-internal-service-key"),
            "clave-interna-de-pruebas-123",
        )

    @patch("identidad.clients.circulacion_client.urlopen")
    def test_contrato_invalido_se_rechaza(self, abrir):
        respuesta = MagicMock(status=200)
        respuesta.read.return_value = b'{"tiene_prestamos_activos": 0}'
        abrir.return_value.__enter__.return_value = respuesta
        with self.assertRaises(CirculacionNoDisponibleError):
            self.cliente.tiene_prestamos_activos(7)
