from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from circulacion.clients import ServicioRemotoNoDisponible
from circulacion.clients.identidad_client import IdentidadNoDisponible, RolRemoto, UsuarioRemoto
from circulacion.models import Prestamo, Sancion
from circulacion.services.devoluciones import registrar_devolucion
from circulacion.services.sanciones import registrar_pago
from circulacion.tests.test_historial import TRANSPORTE, referencias


PRESTAMOS = "/api/prestamos/mios/"
SANCIONES = "/api/sanciones/mias/"


class ConsultasPersonalesTests(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        transporte = patch(TRANSPORTE, side_effect=referencias)
        self.remoto = transporte.start()
        self.addCleanup(transporte.stop)
        self.estudiante = self.cliente(1, "Estudiante", 2)
        self.docente = self.cliente(2, "Docente", 5)

    def cliente(self, pk, rol, limite=5):
        cliente = APIClient()
        cliente.force_authenticate(
            UsuarioRemoto(pk, rol, "lector@example.test", RolRemoto(1, rol, limite)),
        )
        return cliente

    def prestamo(self, usuario=1, ejemplar=20, dias=0, devuelto=False):
        return Prestamo.objects.create(
            usuario_id=usuario, ejemplar_id=ejemplar,
            fecha_prestamo=self.hoy - timedelta(days=80),
            fecha_limite=self.hoy + timedelta(days=dias),
            fecha_devolucion=self.hoy if devuelto else None,
        )

    def multa(self, prestamo, monto="25.50", pagada=False):
        return Sancion.objects.create(
            prestamo=prestamo, tipo="ECONOMICA", monto=Decimal(monto),
            fecha_pago=self.hoy if pagada else None,
        )

    def bloqueo(self, prestamo, inicio, fin):
        return Sancion.objects.create(
            prestamo=prestamo, tipo="BLOQUEO",
            fecha_inicio_bloqueo=self.hoy + timedelta(days=inicio),
            fecha_fin_bloqueo=self.hoy + timedelta(days=fin),
        )

    def test_estudiante_y_docente_sin_datos(self):
        for cliente in (self.estudiante, self.docente):
            prestamos = cliente.get(PRESTAMOS).json()
            sanciones = cliente.get(SANCIONES).json()
            self.assertEqual(prestamos["results"], [])
            self.assertTrue(prestamos["estado_cuenta"]["puede_solicitar"])
            self.assertEqual(sanciones["resumen"], {
                "total_sanciones": 0, "multas_pendientes": 0,
                "monto_total_adeudado": "0.00", "bloqueos_vigentes": 0,
            })
        self.remoto.assert_not_called()

    def test_aislamiento_resultados_resumen_y_cupo(self):
        abierto = self.prestamo()
        vencido = self.prestamo(ejemplar=21, dias=-1)
        ajeno = self.prestamo(usuario=2, ejemplar=22)
        multa = self.multa(abierto)
        otra_multa = self.multa(ajeno, "99.99")
        self.bloqueo(ajeno, 0, 0)
        datos = self.estudiante.get(PRESTAMOS, {"filtro": "activos"}).json()
        self.assertEqual([fila["prestamo_id"] for fila in datos["results"]], [vencido.pk, abierto.pk])
        self.assertEqual(datos["resumen"], {"total": 2, "activos": 2, "vencidos": 1, "devueltos": 0})
        self.assertEqual(datos["estado_cuenta"]["cupos_disponibles"], 0)
        self.assertEqual(datos["estado_cuenta"]["limite_prestamos_activos"], 2)
        self.assertEqual([fila["estado"] for fila in datos["results"]], ["VENCIDO", "EN_PRESTAMO"])
        self.assertEqual([fila["dias_restantes"] for fila in datos["results"]], [0, 0])
        datos = self.docente.get(PRESTAMOS).json()
        self.assertEqual([fila["prestamo_id"] for fila in datos["results"]], [ajeno.pk])
        self.assertEqual(datos["estado_cuenta"]["cupos_disponibles"], 4)
        self.assertTrue(datos["estado_cuenta"]["bloqueo_vigente"])
        for cliente, pk, saldo in ((self.estudiante, multa.pk, "25.50"), (self.docente, otra_multa.pk, "99.99")):
            listado = cliente.get(SANCIONES, {"tipo": "economicas"}).json()
            self.assertEqual([fila["sancion_id"] for fila in listado["results"]], [pk])
            self.assertEqual(listado["resumen"]["monto_total_adeudado"], saldo)

    def test_pagina_filtros_y_bloqueos_limite(self):
        devuelto = self.prestamo(devuelto=True)
        abierto = self.prestamo(ejemplar=21)
        futuro = self.bloqueo(devuelto, 1, 30)
        actual = self.bloqueo(devuelto, 0, 0)
        fin = self.bloqueo(devuelto, -30, -1)
        self.multa(devuelto, pagada=True)
        self.multa(devuelto)
        for filtro, pk, etiqueta in (
            ("programados", futuro.pk, "PROGRAMADO"), ("vigentes", actual.pk, "VIGENTE"),
            ("concluidos", fin.pk, "CONCLUIDO"),
        ):
            datos = self.estudiante.get(SANCIONES, {"tipo": "bloqueos", "estado": filtro}).json()
            fila, = datos["results"]
            self.assertEqual((fila["sancion_id"], fila["estado"], fila["monto"]), (pk, etiqueta, None))
            self.assertEqual(datos["resumen"]["total_sanciones"], 5)
            self.assertEqual(datos["resumen"]["bloqueos_vigentes"], 1)
            self.assertEqual(datos["resumen"]["monto_total_adeudado"], "25.50")
        for ruta in (PRESTAMOS, SANCIONES):
            pagina = self.estudiante.get(ruta, {"page_size": 1}, HTTP_HOST="localhost:8000").json()
            self.assertTrue(pagina["next"].startswith(f"http://localhost:8000{ruta}"))
            siguiente = self.estudiante.get(pagina["next"], HTTP_HOST="localhost:8000").json()
            self.assertTrue(siguiente["previous"].startswith(f"http://localhost:8000{ruta}"))
            self.assertNotEqual(pagina["results"], siguiente["results"])
            self.assertEqual(pagina["resumen"], siguiente["resumen"])
            self.assertEqual(self.estudiante.get(ruta, {"page": 90}).status_code, 404)
        self.assertEqual(self.estudiante.get(PRESTAMOS, {"filtro": "activos"}).json()["results"][0]["prestamo_id"], abierto.pk)
        self.assertEqual(self.estudiante.get(PRESTAMOS, {"filtro": "devueltos"}).json()["results"][0]["dias_restantes"], None)
        self.assertEqual(self.estudiante.get(SANCIONES, {"estado": "pagadas"}).json()["results"][0]["estado"], "PAGADA")

    def test_cuenta_detecta_bloqueo_por_atraso_sin_crear_sanciones(self):
        vencido = self.prestamo(dias=-35)
        cuenta = self.estudiante.get(PRESTAMOS, {"filtro": "vencidos"}).json()["estado_cuenta"]
        self.assertTrue(cuenta["bloqueo_vigente"])
        self.assertEqual(cuenta["bloqueos_vigentes"][0]["prestamo_id"], vencido.pk)
        self.assertEqual(self.estudiante.get(SANCIONES).json()["count"], 0)
        self.assertFalse(Sancion.objects.exists())

    def test_devuelve_y_paga_con_los_servicios_administrativos(self):
        prestamo = self.prestamo(dias=-5)
        self.assertEqual(self.estudiante.get(PRESTAMOS).json()["resumen"]["activos"], 1)
        registrar_devolucion(prestamo.pk)
        cuenta = self.estudiante.get(PRESTAMOS).json()
        self.assertEqual(cuenta["resumen"]["devueltos"], 1)
        self.assertTrue(cuenta["estado_cuenta"]["adeudos_pendientes"])
        sancion = prestamo.sanciones.get()
        self.assertEqual(self.estudiante.get(SANCIONES).json()["resumen"]["monto_total_adeudado"], "25.00")
        registrar_pago(sancion.pk)
        datos = self.estudiante.get(SANCIONES, {"estado": "pagadas"}).json()
        self.assertEqual(datos["results"][0]["estado"], "PAGADA")
        self.assertEqual(datos["resumen"]["monto_total_adeudado"], "0.00")
        self.assertTrue(self.estudiante.get(PRESTAMOS).json()["estado_cuenta"]["puede_solicitar"])

    def test_parametros_manipulados_y_permisos(self):
        self.multa(self.prestamo(usuario=2))
        for ruta in (PRESTAMOS, SANCIONES):
            self.assertEqual(APIClient().get(ruta).status_code, 401)
            self.assertEqual(self.cliente(9, "Bibliotecario").get(ruta).status_code, 403)
            self.assertEqual(self.estudiante.get(ruta, {"usuario_id": 2}).status_code, 400)
            self.assertEqual(self.estudiante.get(ruta, {"page": 0}).status_code, 400)
            self.assertEqual(self.estudiante.get(ruta + "2/").status_code, 404)
            self.assertEqual(self.estudiante.post(ruta, {}, format="json").status_code, 405)
        self.assertEqual(self.estudiante.get("/api/usuarios/2/sanciones/").status_code, 403)
        self.assertEqual(self.estudiante.get(SANCIONES, {"tipo": "economicas", "estado": "vigentes"}).status_code, 400)
        self.assertEqual(self.estudiante.get(SANCIONES, {"tipo": "bloqueos", "estado": "pagadas"}).status_code, 400)
        self.assertEqual(self.estudiante.get(PRESTAMOS, {"filtro": "otro"}).status_code, 400)

    def test_autenticacion_delegada_y_fallo_de_identidad(self):
        for ruta in (PRESTAMOS, SANCIONES):
            with patch("circulacion.authentication.IdentidadClient.validar_token", return_value=None) as validar:
                for token in ("invalido", "expirado", "revocado"):
                    self.assertEqual(APIClient().get(ruta, HTTP_AUTHORIZATION=f"Bearer {token}").status_code, 401)
                    validar.assert_called_with(token)
            with patch("circulacion.authentication.IdentidadClient.validar_token", side_effect=IdentidadNoDisponible):
                self.assertEqual(APIClient().get(ruta, HTTP_AUTHORIZATION="Bearer token").status_code, 503)

    def test_dependencia_indisponible_o_invalida_y_recuperacion(self):
        self.multa(self.prestamo())
        for ruta in (PRESTAMOS, SANCIONES):
            self.remoto.side_effect = ServicioRemotoNoDisponible()
            self.assertEqual(self.estudiante.get(ruta).status_code, 503)
            self.remoto.side_effect = None
            self.remoto.return_value = {"ejemplares": [], "no_encontrados": []}
            self.assertEqual(self.estudiante.get(ruta).status_code, 503)
            self.remoto.side_effect = referencias
            self.remoto.reset_mock()
            self.assertEqual(self.estudiante.get(ruta).status_code, 200)
            self.assertEqual(self.remoto.call_count, 2)
