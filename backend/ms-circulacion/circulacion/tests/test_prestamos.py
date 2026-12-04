from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import MagicMock, patch

from django.db import connections
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone
from rest_framework.test import APIClient

from circulacion.clients import ReferenciaNoEncontrada, ServicioRemotoNoDisponible
from circulacion.clients.identidad_client import RolRemoto, UsuarioRemoto
from circulacion.models import Prestamo, Sancion
from circulacion.services.prestamos import ErrorPrestamo, registrar_prestamo


BASE = "/api/prestamos/"
ELEGIBILIDAD = BASE + "elegibilidad/"
DATOS = {"usuario_id": 7, "ejemplar_id": 9}
CLAVE = "clave-pruebas-internas"


def lector(pk, limite=5):
    return {
        "usuario_id": pk, "nombre": "Lector", "email": "lector@example.org",
        "direccion": None, "telefono": None,
        "rol": {"rol_id": 2, "nombre": "Estudiante", "limite_prestamos_activos": limite},
    }


def ficha(pk, *, bloquear):
    return {
        "ejemplar_id": pk, "estado": "ACTIVO", "libro_id": 1, "codigo_inventario": "INV-09",
        "libro": {"libro_id": 1, "titulo": "Libro", "isbn": "9780000000000"},
    }


class PrestamosTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(
            UsuarioRemoto(1, "Bibliotecario", "bib@example.org", RolRemoto(1, "Bibliotecario", 0)),
        )
        usuario = patch("circulacion.services.prestamos.obtener_lector", side_effect=lector)
        ejemplar = patch("circulacion.services.prestamos.obtener_ficha", side_effect=ficha)
        self.usuario = usuario.start()
        self.ejemplar = ejemplar.start()
        self.addCleanup(usuario.stop)
        self.addCleanup(ejemplar.stop)

    def test_consulta_y_registro_con_contrato_angular(self):
        respuesta = self.client.get(ELEGIBILIDAD, DATOS)
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()
        self.assertTrue(datos["elegible"])
        self.assertEqual(datos["motivos"], [])
        self.assertEqual(datos["bloqueos_vigentes"], [])
        self.assertEqual(datos["prestamos_activos"], 0)
        self.assertEqual(datos["limite_prestamos_activos"], 5)
        self.assertFalse(Prestamo.objects.exists())
        respuesta = self.client.post(BASE, DATOS, format="json")
        self.assertEqual(respuesta.status_code, 201)
        prestamo = Prestamo.objects.get()
        self.assertEqual(prestamo.fecha_limite - prestamo.fecha_prestamo, timedelta(days=30))
        for campo in ("usuario", "ejemplar", "fecha_prestamo", "fecha_limite"):
            self.assertEqual(respuesta.json()[campo], datos[campo])
        self.assertIsNone(respuesta.json()["fecha_devolucion"])
        self.ejemplar.assert_called_with(9, bloquear=True)

    def comprobar_rechazo(self, codigo):
        consulta = self.client.get(ELEGIBILIDAD, DATOS)
        self.assertEqual(consulta.status_code, 200)
        self.assertFalse(consulta.json()["elegible"])
        self.assertEqual(consulta.json()["motivos"][0]["codigo"], codigo)
        registro = self.client.post(BASE, DATOS, format="json")
        self.assertEqual(registro.status_code, 409)
        self.assertEqual(registro.json()["codigo"], codigo)
        return consulta.json()

    def prestamo_previo(self, ejemplar=8, dias_atraso=1, devuelto=False):
        hoy = timezone.localdate()
        limite = hoy - timedelta(days=dias_atraso)
        return Prestamo.objects.create(
            usuario_id=7, ejemplar_id=ejemplar, fecha_prestamo=limite - timedelta(days=30),
            fecha_limite=limite, fecha_devolucion=hoy if devuelto else None,
        )

    def test_vencido_cuenta_para_el_cupo(self):
        self.usuario.side_effect = lambda pk: lector(pk, limite=1)
        self.prestamo_previo()
        self.assertEqual(self.comprobar_rechazo("LIMITE_PRESTAMOS")["prestamos_activos"], 1)

    def test_ejemplar_ocupado(self):
        self.prestamo_previo(ejemplar=9)
        self.comprobar_rechazo("EJEMPLAR_OCUPADO")

    def test_ejemplar_no_operativo(self):
        for estado in ("BAJA", "MANTENIMIENTO"):
            with self.subTest(estado=estado):
                self.ejemplar.side_effect = lambda pk, bloquear: {**ficha(pk, bloquear=bloquear), "estado": estado}
                self.comprobar_rechazo("EJEMPLAR_NO_DISPONIBLE")

    def test_rol_no_lector(self):
        datos = lector(7)
        datos["rol"]["nombre"] = "Bibliotecario"
        self.usuario.side_effect = lambda pk: datos
        self.comprobar_rechazo("ROL_NO_HABILITADO")

    def test_multa_pendiente_y_bloqueo_persistido(self):
        prestamo = self.prestamo_previo(devuelto=True)
        hoy = timezone.localdate()
        sancion = Sancion.objects.create(prestamo=prestamo, tipo="ECONOMICA", monto=5)
        self.comprobar_rechazo("ADEUDO_PENDIENTE")
        sancion.fecha_pago = hoy
        sancion.save()
        Sancion.objects.create(
            prestamo=prestamo, tipo="BLOQUEO", fecha_inicio_bloqueo=hoy, fecha_fin_bloqueo=hoy,
        )
        bloqueos = self.comprobar_rechazo("BLOQUEO_VIGENTE")["bloqueos_vigentes"]
        self.assertEqual(bloqueos[0]["prestamo_id"], prestamo.pk)

    def test_bloqueo_por_atraso_sin_escritura(self):
        prestamo = self.prestamo_previo(dias_atraso=35)
        consulta = self.client.get(ELEGIBILIDAD, DATOS).json()
        self.assertEqual(consulta["motivos"][0]["codigo"], "BLOQUEO_VIGENTE")
        self.assertEqual(consulta["bloqueos_vigentes"][0]["prestamo_id"], prestamo.pk)
        self.assertFalse(Sancion.objects.exists())
        self.assertEqual(self.client.post(BASE, DATOS, format="json").status_code, 409)
        self.assertEqual(self.client.post(BASE, DATOS, format="json").status_code, 409)
        self.assertEqual(Sancion.objects.filter(prestamo=prestamo, tipo="BLOQUEO").count(), 1)

    def test_errores_de_referencia_y_disponibilidad(self):
        for cliente, codigo in ((self.usuario, "USUARIO_NO_ENCONTRADO"), (self.ejemplar, "EJEMPLAR_NO_ENCONTRADO")):
            with self.subTest(codigo=codigo):
                anterior = cliente.side_effect
                cliente.side_effect = ReferenciaNoEncontrada()
                self.assertEqual(self.client.get(ELEGIBILIDAD, DATOS).json()["codigo"], codigo)
                self.assertEqual(self.client.post(BASE, DATOS, format="json").status_code, 404)
                cliente.side_effect = ServicioRemotoNoDisponible()
                self.assertEqual(self.client.get(ELEGIBILIDAD, DATOS).status_code, 503)
                self.assertEqual(self.client.post(BASE, DATOS, format="json").status_code, 503)
                cliente.side_effect = anterior
        self.assertFalse(Prestamo.objects.exists())

    @override_settings(
        INVENTARIO_INTERNAL_BASE_URL="http://inventario:8000", INVENTARIO_INTERNAL_API_KEY=CLAVE,
    )
    def test_timeout_y_respuesta_invalida_de_inventario(self):
        from circulacion.clients import obtener_ficha

        self.ejemplar.side_effect = obtener_ficha
        with patch("circulacion.clients.urlopen") as abrir:
            abrir.side_effect = TimeoutError()
            self.assertEqual(self.client.post(BASE, DATOS, format="json").status_code, 503)
            abrir.side_effect = None
            respuesta = MagicMock(status=200)
            abrir.return_value.__enter__.return_value = respuesta
            for contenido in (b"respuesta no JSON", b'{"ejemplar_id": 9, "estado": "ACTIVO"}'):
                respuesta.read.return_value = contenido
                self.assertEqual(self.client.get(ELEGIBILIDAD, DATOS).status_code, 503)
                self.assertEqual(self.client.post(BASE, DATOS, format="json").status_code, 503)
        self.assertFalse(Prestamo.objects.exists())

    def test_parametros_invalidos(self):
        for datos in ({}, {"usuario_id": 0, "ejemplar_id": "abc"}, {**DATOS, "fecha_limite": "2026-01-01"}):
            self.assertEqual(self.client.get(ELEGIBILIDAD, datos).status_code, 400)
            self.assertEqual(self.client.post(BASE, datos, format="json").status_code, 400)
        self.assertFalse(Prestamo.objects.exists())

    def test_permiso_y_autenticacion(self):
        self.client = APIClient()
        self.assertEqual(self.client.get(ELEGIBILIDAD, DATOS).status_code, 401)
        self.assertEqual(self.client.post(BASE, DATOS, format="json").status_code, 401)
        self.client.force_authenticate(
            UsuarioRemoto(7, "Lector", "lector@example.org", RolRemoto(2, "Estudiante", 5)),
        )
        self.assertEqual(self.client.get(ELEGIBILIDAD, DATOS).status_code, 403)
        self.assertEqual(self.client.post(BASE, DATOS, format="json").status_code, 403)


@skipUnlessDBFeature("has_select_for_update_nowait")
@override_settings(CIRCULACION_INTERNAL_API_KEY=CLAVE)
class ConcurrenciaPrestamosTests(TransactionTestCase):
    def setUp(self):
        usuario = patch("circulacion.services.prestamos.obtener_lector", side_effect=lambda pk: lector(pk, limite=1))
        self.ejemplar = patch("circulacion.services.prestamos.obtener_ficha", side_effect=ficha).start()
        self.addCleanup(patch.stopall)
        usuario.start()

    def registrar(self, usuario_id, ejemplar_id, barrera=None):
        try:
            if barrera:
                barrera.wait(timeout=5)
            registrar_prestamo(usuario_id=usuario_id, ejemplar_id=ejemplar_id)
            return "registrado"
        except ErrorPrestamo as error:
            return error.codigo
        finally:
            connections.close_all()

    def competir(self, primero, segundo):
        barrera = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            solicitudes = [pool.submit(self.registrar, *par, barrera) for par in (primero, segundo)]
            return [solicitud.result(timeout=10) for solicitud in solicitudes]

    def test_dos_lectores_no_pueden_prestar_la_misma_copia(self):
        self.assertCountEqual(self.competir((7, 9), (8, 9)), ["registrado", "EJEMPLAR_OCUPADO"])

    def test_dos_copias_no_superan_el_cupo_del_lector(self):
        self.assertCountEqual(self.competir((7, 9), (7, 10)), ["registrado", "LIMITE_PRESTAMOS"])

    def test_verificacion_desde_inventario_falla_sin_esperar_el_registro(self):
        consultando = Event()
        continuar = Event()

        def esperar_en_inventario(pk, *, bloquear):
            consultando.set()
            if not continuar.wait(timeout=10):
                raise TimeoutError
            return ficha(pk, bloquear=bloquear)

        self.ejemplar.side_effect = esperar_en_inventario
        ruta = "/api/internal/prestamos/verificar-cambio-estado/"
        cliente = APIClient()
        with ThreadPoolExecutor() as pool:
            registro = pool.submit(self.registrar, 7, 9)
            try:
                self.assertTrue(consultando.wait(timeout=5))
                respuesta = cliente.post(ruta, {"ejemplares_ids": [9]}, format="json", HTTP_X_INTERNAL_SERVICE_KEY=CLAVE)
                self.assertEqual(respuesta.status_code, 503)
            finally:
                continuar.set()
            self.assertEqual(registro.result(timeout=5), "registrado")

        respuesta = cliente.post(ruta, {"ejemplares_ids": [9]}, format="json", HTTP_X_INTERNAL_SERVICE_KEY=CLAVE)
        self.assertTrue(respuesta.json()["prestamos_activos"][0]["tiene_prestamo_activo"])
