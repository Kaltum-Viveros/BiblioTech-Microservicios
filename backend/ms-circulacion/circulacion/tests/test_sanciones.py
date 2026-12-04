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
from circulacion.services.sanciones import ErrorSancion, registrar_pago
from circulacion.tests.test_historial import referencias, TRANSPORTE


BASE = "/api/sanciones/"


def crear_prestamo():
    hoy = timezone.localdate()
    return Prestamo.objects.create(
        pk=514271, usuario_id=1, ejemplar_id=20, fecha_prestamo=hoy - timedelta(days=35),
        fecha_limite=hoy - timedelta(days=5), fecha_devolucion=hoy,
    )


def multa(prestamo, monto="25.00", pagada=False):
    return Sancion.objects.create(
        prestamo=prestamo, tipo="ECONOMICA", monto=Decimal(monto),
        fecha_pago=timezone.localdate() if pagada else None,
    )


class SancionesTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(
            UsuarioRemoto(9, "Bibliotecario", "bib@example.org", RolRemoto(1, "Bibliotecario", 0)),
        )
        self.prestamo = crear_prestamo()
        transporte = patch(TRANSPORTE, side_effect=referencias)
        self.remoto = transporte.start()
        self.addCleanup(transporte.stop)

    def bloqueo(self, inicio, fin):
        hoy = timezone.localdate()
        return Sancion.objects.create(
            prestamo=self.prestamo, tipo="BLOQUEO",
            fecha_inicio_bloqueo=hoy + timedelta(days=inicio),
            fecha_fin_bloqueo=hoy + timedelta(days=fin),
        )

    def test_listado_vacio(self):
        self.assertEqual(self.client.get(BASE).json(), {
            "count": 0, "next": None, "previous": None, "results": [],
            "resumen": {"multas_pendientes": 0, "monto_pendiente": "0.00", "bloqueos_vigentes": 0},
        })
        self.remoto.assert_not_called()

    def test_filtros_resumen_y_paginacion(self):
        pendiente = multa(self.prestamo)
        pagada = multa(self.prestamo, pagada=True)
        vigente = self.bloqueo(0, 0)
        futuro = self.bloqueo(1, 30)
        finalizado = self.bloqueo(-30, -1)
        datos = self.client.get(BASE, {"page_size": 1}, HTTP_HOST="localhost:8000").json()
        self.assertEqual(datos["count"], 5)
        self.assertEqual(datos["results"][0]["sancion_id"], finalizado.pk)
        self.assertEqual(datos["resumen"], {
            "multas_pendientes": 1, "monto_pendiente": "25.00", "bloqueos_vigentes": 1,
        })
        self.assertTrue(datos["next"].startswith("http://localhost:8000/"))
        siguiente = self.client.get(datos["next"], HTTP_HOST="localhost:8000").json()
        self.assertEqual(siguiente["results"][0]["sancion_id"], futuro.pk)
        self.assertTrue(siguiente["previous"].startswith("http://localhost:8000/"))
        for estado, sancion, etiqueta in (
            ("pendiente", pendiente, "PENDIENTE"), ("pagada", pagada, "PAGADA"),
            ("vigente", vigente, "VIGENTE"), ("finalizada", finalizado, "FINALIZADA"),
        ):
            datos = self.client.get(BASE, {"estado": estado}).json()
            self.assertEqual(datos["count"], 1)
            self.assertEqual(datos["results"][0]["sancion_id"], sancion.pk)
            self.assertEqual(datos["results"][0]["estado"], etiqueta)
            self.assertEqual(datos["resumen"]["bloqueos_vigentes"], int(estado == "vigente"))
            self.assertEqual(datos["resumen"]["monto_pendiente"], "25.00" if estado == "pendiente" else "0.00")
        self.assertEqual(self.client.get(BASE, {"tipo": "BLOQUEO"}).json()["count"], 3)
        self.assertEqual(self.client.get(BASE, {"page": 90}).status_code, 404)
        self.assertEqual(Sancion.objects.count(), 5)

    def test_busqueda_y_detalle(self):
        sancion = multa(self.prestamo)
        for termino in ("jose", "lectura-1@", "algebra", "9780000000020", "INV-20", "1427"):
            with self.subTest(termino=termino):
                self.assertEqual(self.client.get(BASE, {"q": termino}).json()["results"][0]["sancion_id"], sancion.pk)
        datos = self.client.get(f"{BASE}{sancion.pk}/").json()
        self.assertEqual(datos["monto"], "25.00")
        self.assertEqual(datos["prestamo"]["ejemplar"]["libro"]["isbn"], "9780000000020")
        self.assertEqual(self.client.get(f"{BASE}2147483647/").json()["codigo"], "SANCION_NO_ENCONTRADA")
        self.assertEqual(self.client.get(BASE, {"q": "no coincide"}).json()["count"], 0)

    def test_pago_solo_afecta_multa_seleccionada(self):
        sancion = multa(self.prestamo)
        otra = multa(self.prestamo, "10.00")
        bloqueo = self.bloqueo(-1, 1)
        ruta = f"{BASE}{sancion.pk}/pago/"
        self.assertEqual(self.client.post(ruta, {"monto": "2.00"}, format="json").status_code, 400)
        respuesta = self.client.post(ruta, {}, format="json")
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json()["estado"], "PAGADA")
        self.assertEqual(respuesta.json()["fecha_pago"], timezone.localdate().isoformat())
        self.assertEqual(respuesta.json()["monto"], "25.00")
        repetido = self.client.post(ruta, {}, format="json")
        self.assertEqual(repetido.status_code, 400)
        self.assertEqual(repetido.json()["codigo"], "SANCION_YA_PAGADA")
        respuesta = self.client.post(f"{BASE}{bloqueo.pk}/pago/", {}, format="json")
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(respuesta.json()["codigo"], "SANCION_PAGO_NO_PERMITIDO")
        self.assertEqual(self.client.post(f"{BASE}2147483647/pago/", {}, format="json").status_code, 404)
        otra.refresh_from_db()
        bloqueo.refresh_from_db()
        self.assertIsNone(otra.fecha_pago)
        self.assertIsNone(bloqueo.fecha_pago)

    def test_dependencia_falla_sin_confirmar_pago(self):
        sancion = multa(self.prestamo)
        self.remoto.side_effect = ServicioRemotoNoDisponible()
        for ruta in (BASE, f"{BASE}?q=no-coincide", f"{BASE}{sancion.pk}/"):
            self.assertEqual(self.client.get(ruta).status_code, 503)
        self.assertEqual(self.client.post(f"{BASE}{sancion.pk}/pago/", {}, format="json").status_code, 503)
        sancion.refresh_from_db()
        self.assertIsNone(sancion.fecha_pago)

    def test_permisos_y_validaciones(self):
        sancion = multa(self.prestamo)
        detalle = f"{BASE}{sancion.pk}/"
        pago = detalle + "pago/"
        for filtro in ({"tipo": "multa"}, {"estado": "activo"}, {"page_size": 51}, {"usuario_id": 1}):
            self.assertEqual(self.client.get(BASE, filtro).status_code, 400)
        for ruta in (BASE, detalle):
            self.assertEqual(APIClient().get(ruta).status_code, 401)
        self.assertEqual(APIClient().post(pago, {}, format="json").status_code, 401)
        self.client.force_authenticate(
            UsuarioRemoto(1, "Lector", "lector@example.org", RolRemoto(2, "Estudiante", 5)),
        )
        self.assertEqual(self.client.get(BASE).status_code, 403)
        self.assertEqual(self.client.get(detalle).status_code, 403)
        self.assertEqual(self.client.post(pago, {}, format="json").status_code, 403)
        self.assertEqual(self.client.get("/api/usuarios/1/sanciones/").json()[0]["sancion_id"], sancion.pk)
        self.assertEqual(self.client.get("/api/usuarios/2/sanciones/").status_code, 403)


@skipUnlessDBFeature("has_select_for_update")
class ConcurrenciaPagoTests(TransactionTestCase):
    def test_dos_pagos_conservan_la_primera_fecha(self):
        sancion = multa(crear_prestamo())
        barrera = Barrier(2)

        def cobrar():
            try:
                barrera.wait(timeout=5)
                return registrar_pago(sancion.pk)["fecha_pago"]
            except ErrorSancion as error:
                return str(error.detail["codigo"])
            finally:
                connections.close_all()

        with patch(TRANSPORTE, side_effect=referencias), ThreadPoolExecutor(max_workers=2) as pool:
            solicitudes = [pool.submit(cobrar) for _ in range(2)]
            self.assertCountEqual([s.result(timeout=10) for s in solicitudes], [
                timezone.localdate(), "SANCION_YA_PAGADA",
            ])
        sancion.refresh_from_db()
        self.assertEqual(sancion.fecha_pago, timezone.localdate())
        self.assertEqual(sancion.monto, Decimal("25.00"))
