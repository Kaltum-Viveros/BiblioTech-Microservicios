"""Pruebas unitarias con mocks HTTP para el cliente interno de Catálogo."""

import io
import json
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from django.test import SimpleTestCase, override_settings

from inventario.clients.catalogo_client import (
    CatalogoClient,
    CatalogoNoDisponible,
    LibroNoEncontradoError,
)


CLAVE_PRUEBA = "clave-interna-catalogo-solo-de-prueba-0123456789"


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
    CATALOGO_INTERNAL_BASE_URL="http://ms-catalogo:8000",
    CATALOGO_INTERNAL_API_KEY=CLAVE_PRUEBA,
    CATALOGO_HTTP_TIMEOUT_SECONDS=2,
)
class CatalogoClientTests(SimpleTestCase):
    def test_obtiene_libro_individual_existente(self):
        respuesta = {
            "libro_id": 7,
            "titulo": "Matemáticas discretas",
            "isbn": "9780000000071",
            "fecha_publicacion": None,
        }
        with patch(
            "inventario.clients.catalogo_client.urlopen",
            return_value=RespuestaFalsa(respuesta),
        ) as abrir:
            libro = CatalogoClient().obtener_libro(7)

        solicitud = abrir.call_args.args[0]
        self.assertEqual(solicitud.get_method(), "GET")
        self.assertEqual(solicitud.full_url, "http://ms-catalogo:8000/api/internal/libros/7/")
        self.assertEqual(solicitud.get_header("X-internal-service-key"), CLAVE_PRUEBA)
        self.assertEqual(libro["titulo"], "Matemáticas discretas")
        self.assertEqual(libro["isbn"], "9780000000071")

    def test_libro_404_lanza_libro_no_encontrado(self):
        with patch(
            "inventario.clients.catalogo_client.urlopen",
            side_effect=HTTPError(
                "http://ms-catalogo:8000/api/internal/libros/999/",
                404,
                "Not Found",
                None,
                None,
            ),
        ):
            with self.assertRaises(LibroNoEncontradoError):
                CatalogoClient().obtener_libro(999)

    def test_error_http_distinto_de_404_en_detalle_lanza_503(self):
        for codigo in (403, 500, 502):
            with self.subTest(codigo=codigo):
                with patch(
                    "inventario.clients.catalogo_client.urlopen",
                    side_effect=HTTPError(
                        "http://ms-catalogo:8000/api/internal/libros/7/",
                        codigo,
                        "Error",
                        None,
                        None,
                    ),
                ):
                    with self.assertRaises(CatalogoNoDisponible):
                        CatalogoClient().obtener_libro(7)

    def test_respuesta_invalida_en_detalle_lanza_503(self):
        for invalida in (
            b"no-json",
            {"libro_id": 99, "titulo": "Otro", "isbn": "123"},
            {"libro_id": 7, "titulo": 123, "isbn": "123"},
        ):
            with self.subTest(invalida=invalida):
                with patch(
                    "inventario.clients.catalogo_client.urlopen",
                    return_value=RespuestaFalsa(invalida),
                ):
                    with self.assertRaises(CatalogoNoDisponible):
                        CatalogoClient().obtener_libro(7)

    def test_obtener_libro_rechaza_id_no_positivo(self):
        for invalido in (0, -1, "7", True):
            with self.subTest(invalido=invalido):
                with self.assertRaises(ValueError):
                    CatalogoClient().obtener_libro(invalido)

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
            with self.assertRaises(CatalogoNoDisponible):
                CatalogoClient().obtener_libro(1)
            abrir.assert_not_called()

    def test_falla_ante_error_de_red(self):
        with patch(
            "inventario.clients.catalogo_client.urlopen",
            side_effect=URLError("Servicio inaccesible"),
        ):
            with self.assertRaises(CatalogoNoDisponible):
                CatalogoClient().resolver_libros([1])
            with self.assertRaises(CatalogoNoDisponible):
                CatalogoClient().obtener_libro(1)

    def test_falla_si_catalogo_omite_ids_solicitados(self):
        incompleta = {"libros": [], "no_encontrados": []}
        with patch(
            "inventario.clients.catalogo_client.urlopen",
            return_value=RespuestaFalsa(incompleta),
        ):
            with self.assertRaises(CatalogoNoDisponible):
                CatalogoClient().resolver_libros([1])
