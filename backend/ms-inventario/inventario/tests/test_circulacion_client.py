"""Pruebas unitarias con mocks HTTP para el cliente interno de Circulación."""

import json
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from django.test import SimpleTestCase, override_settings

from inventario.clients.circulacion_client import (
    CirculacionClient,
    CirculacionNoDisponible,
)


CLAVE_CIRC = "clave-interna-circulacion-solo-prueba-0123456789"


class RespuestaFalsa:
    def __init__(self, datos, status=200):
        self.status = status
        if isinstance(datos, (dict, list)):
            self._raw = json.dumps(datos).encode("utf-8")
        else:
            self._raw = datos

    def read(self, _n=-1):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@override_settings(
    CIRCULACION_INTERNAL_BASE_URL="http://ms-circulacion:8000",
    CIRCULACION_INTERNAL_API_KEY=CLAVE_CIRC,
    CIRCULACION_HTTP_TIMEOUT_SECONDS=2,
)
class CirculacionClientTests(SimpleTestCase):
    def test_consulta_por_lotes_deduplica_y_valida_cobertura(self):
        respuesta = {
            "prestamos_activos": [
                {"ejemplar_id": 1, "tiene_prestamo_activo": True},
                {"ejemplar_id": 2, "tiene_prestamo_activo": False},
            ]
        }
        with patch(
            "inventario.clients.circulacion_client.urlopen",
            return_value=RespuestaFalsa(respuesta),
        ) as abrir:
            obtenido = CirculacionClient().consultar_prestamos_activos([1, 2, 1])

        solicitud = abrir.call_args.args[0]
        self.assertEqual(solicitud.get_method(), "POST")
        self.assertEqual(
            solicitud.full_url,
            "http://ms-circulacion:8000/api/internal/prestamos/activos/consultar/",
        )
        self.assertEqual(solicitud.get_header("X-internal-service-key"), CLAVE_CIRC)
        self.assertEqual(json.loads(solicitud.data.decode("utf-8")), {"ejemplares_ids": [1, 2]})
        self.assertEqual(obtenido, {1: True, 2: False})

    def test_divide_consultas_mayores_a_cien_en_lotes(self):
        def simular_respuesta(solicitud, timeout=2):
            ids = json.loads(solicitud.data.decode("utf-8"))["ejemplares_ids"]
            return RespuestaFalsa({
                "prestamos_activos": [
                    {"ejemplar_id": pk, "tiene_prestamo_activo": False} for pk in ids
                ]
            })

        with patch(
            "inventario.clients.circulacion_client.urlopen",
            side_effect=simular_respuesta,
        ) as abrir:
            resultado = CirculacionClient().consultar_prestamos_activos(list(range(1, 206)))

        self.assertEqual(abrir.call_count, 3)
        self.assertEqual(len(resultado), 205)

    def test_lista_vacia_no_consulta_red(self):
        with patch("inventario.clients.circulacion_client.urlopen") as abrir:
            self.assertEqual(CirculacionClient().consultar_prestamos_activos([]), {})
            abrir.assert_not_called()

    def test_rechaza_ids_no_positivos(self):
        for invalido in ([0], [-1], ["1"], [True]):
            with self.subTest(invalido=invalido):
                with self.assertRaises(ValueError):
                    CirculacionClient().consultar_prestamos_activos(invalido)

    @override_settings(CIRCULACION_INTERNAL_API_KEY="corta")
    def test_clave_insegura_o_vacia_devuelve_503_sin_llamar_red(self):
        with patch("inventario.clients.circulacion_client.urlopen") as abrir:
            with self.assertRaises(CirculacionNoDisponible):
                CirculacionClient().consultar_prestamos_activos([1])
            abrir.assert_not_called()

    def test_fallos_red_http_y_timeout_devuelven_503(self):
        errores = [
            URLError("caída"),
            TimeoutError("timeout"),
            HTTPError("http://ms-circulacion:8000", 500, "Error", None, None),
        ]
        for err in errores:
            with self.subTest(err=type(err).__name__):
                with patch("inventario.clients.circulacion_client.urlopen", side_effect=err):
                    with self.assertRaises(CirculacionNoDisponible):
                        CirculacionClient().consultar_prestamos_activos([1])

    def test_respuestas_malformadas_o_incompletas_devuelven_503(self):
        invalidas = [
            b"no-json",
            {},
            {"prestamos_activos": []},
            {"prestamos_activos": [{"ejemplar_id": 1, "tiene_prestamo_activo": "false"}]},
            {"prestamos_activos": [{"ejemplar_id": 1, "tiene_prestamo_activo": 0}]},
            {"prestamos_activos": [{"ejemplar_id": 1, "tiene_prestamo_activo": 1}]},
            {"prestamos_activos": [{"ejemplar_id": 1, "tiene_prestamo_activo": None}]},
            {
                "prestamos_activos": [
                    {"ejemplar_id": 1, "tiene_prestamo_activo": False},
                    {"ejemplar_id": 1, "tiene_prestamo_activo": False},
                ]
            },
        ]
        for payload in invalidas:
            with self.subTest(payload=payload):
                with patch(
                    "inventario.clients.circulacion_client.urlopen",
                    return_value=RespuestaFalsa(payload),
                ):
                    with self.assertRaises(CirculacionNoDisponible):
                        CirculacionClient().consultar_prestamos_activos([1])

        incompletas_lote = [
            {"prestamos_activos": [{"ejemplar_id": 1, "tiene_prestamo_activo": False}]},
            {
                "prestamos_activos": [
                    {"ejemplar_id": 1, "tiene_prestamo_activo": False},
                    {"ejemplar_id": 1, "tiene_prestamo_activo": True},
                ]
            },
        ]
        for payload in incompletas_lote:
            with self.subTest(incompletas_lote=payload):
                with patch(
                    "inventario.clients.circulacion_client.urlopen",
                    return_value=RespuestaFalsa(payload),
                ):
                    with self.assertRaises(CirculacionNoDisponible):
                        CirculacionClient().consultar_prestamos_activos([1, 2])
