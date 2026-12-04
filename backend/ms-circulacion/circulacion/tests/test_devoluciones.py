from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.db import connections
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone
from rest_framework.test import APIClient

from circulacion.clients import ServicioRemotoNoDisponible
from circulacion.clients.identidad_client import RolRemoto, UsuarioRemoto
from circulacion.models import Prestamo, Sancion
from circulacion.services.devoluciones import registrar_devolucion
from circulacion.services.prestamos import ErrorPrestamo


BUSQUEDA = "/api/devoluciones/prestamos-activos/"


def ruta(prestamo_id):
    return f"/api/prestamos/{prestamo_id}/devolucion/"


def nuevo_prestamo(copia=21, atraso=5, devuelto=False, pk=None):
    hoy = timezone.localdate()
    return Prestamo.objects.create(
        pk=pk, usuario_id=7, ejemplar_id=copia, ejemplar_activo_id=None if devuelto else copia,
        fecha_prestamo=hoy - timedelta(days=100), fecha_limite=hoy - timedelta(days=atraso),
        fecha_devolucion=hoy if devuelto else None,
    )


def referencias(base, clave, url, *, payload, timeout):
    if "usuarios_ids" in payload:
        assert url.endswith("?ficha=1")
        return {"no_encontrados": [], "usuarios": [{
            "usuario_id": pk, "nombre": "Esmeralda Pérez", "email": "lectora@example.test",
            "direccion": None, "telefono": None,
            "rol": {"rol_id": 2, "nombre": "Estudiante", "limite_prestamos_activos": 5},
        } for pk in payload["usuarios_ids"]]}
    if "ejemplares_ids" in payload:
        return {"no_encontrados": [], "ejemplares": [{
            "ejemplar_id": pk, "libro_id": 1, "codigo_inventario": f"COP-{pk}",
            "estado": "MANTENIMIENTO",
        } for pk in payload["ejemplares_ids"]]}
    return {"no_encontrados": [], "libros": [{"libro_id": 1, "titulo": "Obra", "isbn": "1234567890"}]}


class DevolucionesTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(
            UsuarioRemoto(1, "Bibliotecario", "bib@example.test", RolRemoto(1, "Bibliotecario", 0)),
        )
        simulacion = patch("circulacion.clients.historial.obtener_referencia", side_effect=referencias)
        self.remoto = simulacion.start()
        self.addCleanup(simulacion.stop)

    def test_busqueda_por_criterios_orden_y_paginacion(self):
        primero = nuevo_prestamo(atraso=6, pk=712345)
        segundo = nuevo_prestamo(copia=22, atraso=6)
        nuevo_prestamo(copia=23, atraso=100, devuelto=True)
        for termino in ("COP-21", str(primero.pk), "ESMERALDA", "lectora@example"):
            datos = self.client.get(BUSQUEDA, {"q": termino, "page_size": 1}, HTTP_HOST="localhost:8000").json()
            self.assertEqual(datos["count"], 1 if termino in ("COP-21", str(primero.pk)) else 2)
            fila = datos["results"][0]
            self.assertEqual(fila["prestamo"]["prestamo_id"], primero.pk)
            self.assertEqual(fila["prestamo"]["ejemplar"]["libro"]["titulo"], "Obra")
            self.assertEqual(fila["prestamo"]["usuario"]["rol"]["nombre"], "Estudiante")
            self.assertEqual((fila["dias_retraso"], fila["monto_multa"]), (6, "30.00"))
        siguiente = self.client.get(datos["next"], HTTP_HOST="localhost:8000").json()
        self.assertTrue(datos["next"].startswith("http://localhost:8000/"))
        self.assertEqual(siguiente["results"][0]["prestamo"]["prestamo_id"], segundo.pk)
        self.assertEqual(self.client.get(BUSQUEDA, {"q": "COP-23"}).json()["count"], 0)
        self.assertEqual(self.client.get(BUSQUEDA, {"q": "Esmeralda", "page": 9}).status_code, 404)

    def test_sin_retraso_en_el_limite_y_cinco_dias(self):
        for atraso, monto in ((-1, "0.00"), (0, "0.00"), (5, "25.00")):
            with self.subTest(atraso=atraso):
                prestamo = nuevo_prestamo(copia=21 + atraso, atraso=atraso)
                respuesta = self.client.post(ruta(prestamo.pk), {}, format="json")
                self.assertEqual(respuesta.status_code, 200)
                datos = respuesta.json()
                self.assertEqual(datos["monto_multa"], monto)
                self.assertEqual(datos["ejemplar_estado"], "MANTENIMIENTO")
                self.assertEqual(datos["fecha_devolucion"], timezone.localdate().isoformat())
                self.assertEqual(datos["sancion_generada"], atraso > 0)
                self.assertEqual("sancion_id" in datos, atraso > 0)
                prestamo.refresh_from_db()
                self.assertIsNone(prestamo.ejemplar_activo_id)

    def test_repeticion_y_bloqueo_pendiente(self):
        prestamo = nuevo_prestamo(atraso=35)
        primera = self.client.post(ruta(prestamo.pk), {}, format="json").json()
        repeticion = self.client.post(ruta(prestamo.pk), {}, format="json")
        self.assertEqual(repeticion.status_code, 400)
        self.assertEqual(repeticion.json()["codigo"], "PRESTAMO_YA_DEVUELTO")
        self.assertEqual(prestamo.sanciones.filter(tipo="ECONOMICA").count(), 1)
        self.assertEqual(prestamo.sanciones.filter(tipo="BLOQUEO").count(), 1)
        self.assertEqual(self.client.get(ruta(prestamo.pk)).json()["fecha_devolucion"], primera["fecha_devolucion"])

    def test_fallo_de_multa_revierte_fecha_y_bloqueo(self):
        prestamo = nuevo_prestamo(atraso=35)
        crear = Sancion.objects.create

        def fallar_multa(**datos):
            if datos["tipo"] == "ECONOMICA":
                raise RuntimeError("falló escritura")
            return crear(**datos)

        with patch.object(Sancion.objects, "create", side_effect=fallar_multa):
            with self.assertRaises(RuntimeError):
                registrar_devolucion(prestamo.pk)
        prestamo.refresh_from_db()
        self.assertIsNone(prestamo.fecha_devolucion)
        self.assertEqual(prestamo.ejemplar_activo_id, prestamo.ejemplar_id)
        self.assertFalse(prestamo.sanciones.exists())

    def test_fallo_remoto_y_recuperacion_despues_del_commit(self):
        prestamo = nuevo_prestamo()
        self.remoto.side_effect = ServicioRemotoNoDisponible()
        self.assertEqual(self.client.get(BUSQUEDA, {"q": "COP"}).status_code, 503)
        self.assertEqual(self.client.get(ruta(prestamo.pk)).status_code, 404)
        respuesta = self.client.post(ruta(prestamo.pk), {}, format="json")
        self.assertEqual(respuesta.status_code, 503)
        self.assertEqual(respuesta.json()["codigo"], "DEVOLUCION_REGISTRADA_ESTADO_NO_DISPONIBLE")
        recibo = self.client.get(ruta(prestamo.pk))
        self.assertEqual(recibo.status_code, 200)
        self.assertEqual(recibo.json()["monto_multa"], "25.00")
        self.assertEqual(recibo.json()["sancion_id"], respuesta.json()["sancion_id"])
        self.assertEqual(self.client.post(ruta(prestamo.pk), {}, format="json").status_code, 400)
        self.assertEqual(prestamo.sanciones.filter(tipo="ECONOMICA").count(), 1)

    def test_validaciones_y_permisos(self):
        prestamo = nuevo_prestamo()
        for datos in ({}, {"q": " "}, {"q": "COP", "page": 0}, {"q": "COP", "page_size": 101}):
            self.assertEqual(self.client.get(BUSQUEDA, datos).status_code, 400)
        self.assertEqual(self.client.post(ruta(0), {}, format="json").status_code, 400)
        self.assertEqual(self.client.post(ruta(999), {}, format="json").status_code, 404)
        self.assertEqual(self.client.post(ruta(prestamo.pk), {"fecha_devolucion": "2026-01-01"}, format="json").status_code, 400)
        self.assertEqual(APIClient().get(BUSQUEDA, {"q": "COP"}).status_code, 401)
        self.assertEqual(APIClient().post(ruta(prestamo.pk), {}, format="json").status_code, 401)
        self.client.force_authenticate(
            UsuarioRemoto(7, "Lector", "lector@example.test", RolRemoto(2, "Estudiante", 5)),
        )
        self.assertEqual(self.client.get(BUSQUEDA, {"q": "COP"}).status_code, 403)
        self.assertEqual(self.client.post(ruta(prestamo.pk), {}, format="json").status_code, 403)
        self.assertEqual(self.client.get(ruta(prestamo.pk)).status_code, 403)


@skipUnlessDBFeature("has_select_for_update")
class ConcurrenciaDevolucionTests(TransactionTestCase):
    def test_mysql_dos_devoluciones_una_fecha_y_una_multa(self):
        prestamo = nuevo_prestamo()
        barrera = Barrier(2)

        def devolver():
            try:
                barrera.wait(timeout=5)
                registrar_devolucion(prestamo.pk)
                return 200
            except ErrorPrestamo as error:
                self.assertEqual(error.codigo, "PRESTAMO_YA_DEVUELTO")
                return error.estado
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            solicitudes = [pool.submit(devolver) for _ in range(2)]
            self.assertCountEqual([solicitud.result(timeout=10) for solicitud in solicitudes], [200, 400])
        prestamo.refresh_from_db()
        self.assertEqual(prestamo.fecha_devolucion, timezone.localdate())
        self.assertEqual(prestamo.sanciones.get(tipo="ECONOMICA").monto, Decimal("25.00"))
