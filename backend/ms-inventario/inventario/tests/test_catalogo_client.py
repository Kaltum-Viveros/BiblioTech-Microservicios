"""Pruebas unitarias con mocks HTTP para el cliente interno de Catálogo."""

import io
import json
from unittest.mock import patch
from urllib.error import URLError

from django.test import SimpleTestCase, override_settings

from inventario.clients.catalogo_client import CatalogoClient, CatalogoNoDisponible


CLAVE_PRUEBA = "clave-interna-catalogo-solo-de-prueba-0123456789"


class RespuestaFalsa:
    def __init__(self, datos, status=200):
        self.status = status
        self._raw = json.dumps(datos).encode("utf-8")

    def read(self, _n=-1):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@override_settings(
    CATALOGO_INTERNAL_BASE_URL="http://ms-catalogo:8000",
    CATALOGO_INTERNAL_API_KEY=CLAVE_PRUEBA,
    CATALOGO_HTTP_TIMEOUT_SECONDS=2,
)
class CatalogoClientTests(SimpleTestCase):
    def test_resuelve_libros_y_deduplica_peticion(self):
        respuesta = {
            "libros": [
                {
                    "libro_id": 105,
                    "titulo": "Arquitectura de software: fundamentos",
                    "isbn": "9780000000019",
                    "fecha_publicacion": "2011-01-10",
                }
            ],
            "no_encontrados": [999],
        }
        with patch(
            "inventario.clients.catalogo_client.urlopen",
            return_value=RespuestaFalsa(respuesta),
        ) as abrir:
            obtenido = CatalogoClient().resolver_libros([105, 105, 999])

        solicitud = abrir.call_args.args[0]
        self.assertEqual(solicitud.full_url, "http://ms-catalogo:8000/api/internal/libros/resolver/")
        self.assertEqual(solicitud.get_header("X-internal-service-key"), CLAVE_PRUEBA)
        self.assertEqual(json.loads(solicitud.data.decode("utf-8")), {"libros_ids": [105, 999]})
        self.assertEqual(obtenido["libros"][105]["isbn"], "9780000000019")
        self.assertEqual(obtenido["no_encontrados"], [999])

    def test_lista_vacia_no_consulta_red(self):
        with patch("inventario.clients.catalogo_client.urlopen") as abrir:
            self.assertEqual(
                CatalogoClient().resolver_libros([]),
                {"libros": {}, "no_encontrados": []},
            )
            abrir.assert_not_called()

    def test_rechaza_ids_no_positivos(self):
        for invalido in ([0], [-5], ["1"]):
            with self.subTest(invalido=invalido):
                with self.assertRaises(ValueError):
                    CatalogoClient().resolver_libros(invalido)

    @override_settings(CATALOGO_INTERNAL_API_KEY="")
    def test_falla_cerrado_si_falta_clave_interna(self):
        with patch("inventario.clients.catalogo_client.urlopen") as abrir:
            with self.assertRaises(CatalogoNoDisponible):
                CatalogoClient().resolver_libros([1])
            abrir.assert_not_called()

    def test_falla_ante_error_de_red(self):
        with patch(
            "inventario.clients.catalogo_client.urlopen",
            side_effect=URLError("Servicio inaccesible"),
        ):
            with self.assertRaises(CatalogoNoDisponible):
                CatalogoClient().resolver_libros([1])

    def test_falla_si_catalogo_omite_ids_solicitados(self):
        incompleta = {"libros": [], "no_encontrados": []}
        with patch(
            "inventario.clients.catalogo_client.urlopen",
            return_value=RespuestaFalsa(incompleta),
        ):
            with self.assertRaises(CatalogoNoDisponible):
                CatalogoClient().resolver_libros([1])
