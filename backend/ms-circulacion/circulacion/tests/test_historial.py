from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from circulacion.clients import ServicioRemotoNoDisponible
from circulacion.clients.historial import resolver_ejemplares
from circulacion.clients.identidad_client import RolRemoto, UsuarioRemoto
from circulacion.models import Prestamo


RUTA = "/api/prestamos/"
TRANSPORTE = "circulacion.clients.historial.obtener_referencia"


def referencias(base, clave, ruta, *, payload, timeout):
    recurso, = payload
    ids = payload[recurso]
    if recurso == "usuarios_ids":
        return {"usuarios": [
            {"usuario_id": pk, "nombre": "José Pérez" if pk == 1 else "Lucía",
             "email": f"lectura-{pk}@example.org",
             "rol": {"rol_id": 5, "nombre": "Estudiante", "limite_prestamos_activos": 5}}
            for pk in ids
        ], "no_encontrados": []}
    if recurso == "ejemplares_ids":
        return {"ejemplares": [
            {"ejemplar_id": pk, "libro_id": pk, "codigo_inventario": f"INV-{pk}"}
            for pk in ids
        ], "no_encontrados": []}
    if recurso == "libros_ids":
        return {"libros": [
            {"libro_id": pk, "titulo": "Álgebra lineal" if pk == 20 else "Historia",
             "isbn": f"97800000000{pk}"}
            for pk in ids
        ], "no_encontrados": []}
    raise AssertionError(ruta)


class HistorialTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(
            UsuarioRemoto(5, "Bibliotecario", "bib@example.org", RolRemoto(1, "Bibliotecario", 0)),
        )
        transporte = patch(TRANSPORTE, side_effect=referencias)
        self.remoto = transporte.start()
        self.addCleanup(transporte.stop)
        self.hoy = timezone.localdate()

    def prestamo(self, usuario, ejemplar, dias, *, devuelto=False, antiguedad=30, pk=None):
        return Prestamo.objects.create(
            pk=pk, usuario_id=usuario, ejemplar_id=ejemplar,
            fecha_prestamo=self.hoy - timedelta(days=antiguedad),
            fecha_limite=self.hoy + timedelta(days=dias),
            fecha_devolucion=self.hoy if devuelto else None,
        )

    def test_vacio(self):
        respuesta = self.client.get(RUTA)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {
            "count": 0, "next": None, "previous": None, "results": [],
            "resumen": {"total": 0, "en_prestamo": 0, "vencidos": 0, "devueltos": 0},
        })
        self.remoto.assert_not_called()

    def test_filtros_frontera_y_resumen_global(self):
        hoy = self.prestamo(1, 20, 0)
        atrasado = self.prestamo(1, 21, -1)
        devuelto = self.prestamo(2, 22, -5, devuelto=True)
        for filtro, prestamo, estado, restantes in (
            ("en_prestamo", hoy, "EN_PRESTAMO", 0),
            ("vencidos", atrasado, "VENCIDO", 0),
            ("devueltos", devuelto, "DEVUELTO", None),
        ):
            with self.subTest(filtro=filtro):
                respuesta = self.client.get(RUTA, {"estado": filtro}).json()
                fila, = respuesta["results"]
                self.assertEqual(respuesta["count"], 1)
                self.assertEqual(respuesta["resumen"], {"total": 3, "en_prestamo": 1, "vencidos": 1, "devueltos": 1})
                self.assertEqual((fila["prestamo_id"], fila["estado"], fila["dias_restantes"]), (prestamo.pk, estado, restantes))
                self.assertEqual(fila["usuario"]["rol"], "Estudiante")
                self.assertEqual(fila["libro"]["libro_id"], prestamo.ejemplar_id)

    def test_criterios_y_filtros_antes_de_paginar(self):
        buscado = self.prestamo(1, 20, 0, antiguedad=40, pk=456789)
        otro = self.prestamo(2, 21, 0)
        for criterio in ("  JOSE  ", "lectura-1@", str(buscado.pk), "algebra", "9780000000020", "inv-20"):
            with self.subTest(criterio=criterio):
                datos = self.client.get(RUTA, {"q": criterio, "page_size": 1}).json()
                self.assertEqual(datos["count"], 1)
                self.assertEqual(datos["results"][0]["prestamo_id"], buscado.pk)
                self.assertIsNone(datos["next"])
                self.assertEqual(datos["resumen"]["total"], 2)
        self.assertEqual(self.client.get(RUTA, {"q": "álgebra", "estado": "vencidos"}).json()["count"], 0)
        self.assertEqual(self.client.get(RUTA, {"q": "Historia"}).json()["results"][0]["prestamo_id"], otro.pk)

    def test_orden_paginacion_enlaces_y_resolucion_por_pagina(self):
        antiguo = self.prestamo(1, 20, 1, antiguedad=40)
        primero = self.prestamo(2, 21, 1)
        ultimo = self.prestamo(3, 22, 1)
        respuesta = self.client.get(RUTA, {"estado": "todos", "page_size": 2}, HTTP_HOST="localhost:8000")
        datos = respuesta.json()
        self.assertEqual([fila["prestamo_id"] for fila in datos["results"]], [ultimo.pk, primero.pk])
        self.assertEqual(datos["count"], 3)
        self.assertIsNone(datos["previous"])
        self.assertTrue(datos["next"].startswith("http://localhost:8000/api/prestamos/?"))
        self.assertEqual(self.remoto.call_count, 3)
        self.assertEqual(self.remoto.call_args_list[0].kwargs["payload"], {"usuarios_ids": [3, 2]})
        segunda = self.client.get(datos["next"], HTTP_HOST="localhost:8000").json()
        self.assertEqual([fila["prestamo_id"] for fila in segunda["results"]], [antiguo.pk])
        self.assertTrue(segunda["previous"].startswith("http://localhost:8000/api/prestamos/?"))
        self.assertIsNone(segunda["next"])
        self.assertEqual(self.client.get(RUTA, {"page": 4}).status_code, 404)

    def test_parametros_invalidos(self):
        for params in ({"estado": "activos"}, {"page": 0}, {"page_size": 51}, {"q": "x" * 101}, {"orden": "asc"}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(RUTA, params).status_code, 400)
        self.remoto.assert_not_called()

    def test_permisos(self):
        sin_sesion = APIClient()
        self.assertEqual(sin_sesion.get(RUTA).status_code, 401)
        with patch("circulacion.authentication.IdentidadClient.validar_token", return_value=None):
            self.assertEqual(sin_sesion.get(RUTA, HTTP_AUTHORIZATION="Bearer invalido").status_code, 401)
        self.client.force_authenticate(
            UsuarioRemoto(1, "Lector", "lector@example.org", RolRemoto(5, "Estudiante", 5)),
        )
        self.assertEqual(self.client.get(RUTA).status_code, 403)
        self.remoto.assert_not_called()

    def test_dependencia_caida_faltante_o_respuesta_invalida(self):
        self.prestamo(1, 20, 0)
        for ruta, recurso in (("usuarios", "usuarios"), ("ejemplares", "ejemplares"), ("libros", "libros")):
            for fallo in ("caida", "faltante", "invalida"):
                with self.subTest(ruta=ruta, fallo=fallo):
                    def responder(*args, **kwargs):
                        if f"/{ruta}/" not in args[2]:
                            return referencias(*args, **kwargs)
                        if fallo == "caida":
                            raise ServicioRemotoNoDisponible()
                        if fallo == "faltante":
                            return {recurso: [], "no_encontrados": [1]}
                        return {recurso: [{"dato": "invalido"}], "no_encontrados": []}
                    self.remoto.side_effect = responder
                    self.assertEqual(self.client.get(RUTA).status_code, 503)
                    self.assertEqual(self.client.get(RUTA, {"q": "sin coincidencias"}).status_code, 503)

    def test_lotes_de_cien_sin_duplicados(self):
        ids = list(range(1, 104))
        self.assertEqual(set(resolver_ejemplares([1, *ids])), set(ids))
        self.assertEqual(
            [len(llamada.kwargs["payload"]["ejemplares_ids"]) for llamada in self.remoto.call_args_list],
            [100, 3],
        )
