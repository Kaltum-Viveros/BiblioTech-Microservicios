"""Pruebas unitarias de repositorio y servicio de ejemplares con Catálogo simulado."""

from unittest.mock import MagicMock

from django.db import IntegrityError
from django.test import TestCase

from inventario.clients.catalogo_client import (
    CatalogoClient,
    CatalogoNoDisponible,
    LibroNoEncontradoError,
)
from inventario.clients.circulacion_client import (
    CirculacionClient,
    CirculacionNoDisponible,
)
from inventario.models import Ejemplar, EstadoEjemplar
from inventario.repositories.ejemplar_repository import (
    DjangoEjemplarRepository,
    IEjemplarRepository,
)
from inventario.services.ejemplar_service import (
    CodigoInventarioDuplicadoError,
    CodigoInventarioInvalidoError,
    EjemplarConPrestamoActivoError,
    EjemplarNoEncontradoError,
    EjemplarService,
    EstadoEjemplarInvalidoError,
    OperacionDependienteCirculacionError,
)


class EjemplarRepositoryServiceTests(TestCase):
    def setUp(self):
        self.catalogo_mock = MagicMock(spec=CatalogoClient)
        self.catalogo_mock.obtener_libro.side_effect = lambda libro_id: {
            "libro_id": libro_id,
            "titulo": f"Libro #{libro_id}",
            "isbn": f"978000000{libro_id:04d}",
            "fecha_publicacion": None,
        }
        self.circulacion_mock = MagicMock(spec=CirculacionClient)
        self.circulacion_mock.consultar_prestamos_activos.side_effect = (
            lambda ids: {pk: False for pk in ids}
        )
        self.repo = DjangoEjemplarRepository()
        self.service = EjemplarService(
            ejemplar_repository=self.repo,
            catalogo_client=self.catalogo_mock,
            circulacion_client=self.circulacion_mock,
        )

    def test_repositorio_lista_filtra_y_ordena_por_ejemplar_id(self):
        e1 = self.repo.crear(Ejemplar(libro_id=10, codigo_inventario="REP-01", estado="ACTIVO"))
        e2 = self.repo.crear(Ejemplar(libro_id=10, codigo_inventario="REP-02", estado="MANTENIMIENTO"))
        e3 = self.repo.crear(Ejemplar(libro_id=20, codigo_inventario="OTRO-01", estado="BAJA"))

        self.assertEqual([e.ejemplar_id for e in self.repo.listar()], [e1.ejemplar_id, e2.ejemplar_id, e3.ejemplar_id])
        self.assertEqual([e.ejemplar_id for e in self.repo.listar({"libro_id": 10})], [e1.ejemplar_id, e2.ejemplar_id])
        self.assertEqual([e.ejemplar_id for e in self.repo.listar({"estado": "BAJA"})], [e3.ejemplar_id])
        self.assertEqual([e.ejemplar_id for e in self.repo.listar({"codigo_inventario": "rep"})], [e1.ejemplar_id, e2.ejemplar_id])
        self.assertEqual(self.repo.obtener_por_codigo("  rep-02 ").ejemplar_id, e2.ejemplar_id)

    def test_registrar_ejemplar_normaliza_codigo_y_asigna_activo_por_defecto(self):
        ejemplar, libro = self.service.registrar_ejemplar({
            "libro_id": 7,
            "codigo_inventario": "  INV-007  ",
        })
        self.assertEqual(ejemplar.libro_id, 7)
        self.assertEqual(ejemplar.codigo_inventario, "INV-007")
        self.assertEqual(ejemplar.estado, EstadoEjemplar.ACTIVO)
        self.assertEqual(libro["libro_id"], 7)
        self.catalogo_mock.obtener_libro.assert_called_once_with(7)

    def test_registrar_ejemplar_con_libro_inexistente_falla_sin_crear(self):
        self.catalogo_mock.obtener_libro.side_effect = LibroNoEncontradoError("No existe")
        with self.assertRaises(LibroNoEncontradoError):
            self.service.registrar_ejemplar({"libro_id": 99999, "codigo_inventario": "NOLIB-1"})
        self.assertEqual(Ejemplar.objects.count(), 0)

    def test_registrar_ejemplar_con_catalogo_caido_falla_sin_crear(self):
        self.catalogo_mock.obtener_libro.side_effect = CatalogoNoDisponible()
        with self.assertRaises(CatalogoNoDisponible):
            self.service.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "CAIDO-1"})
        self.assertEqual(Ejemplar.objects.count(), 0)

    def test_registrar_ejemplar_rechaza_codigo_duplicado_y_captura_integrity_error(self):
        self.service.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "DUP-01"})
        with self.assertRaises(CodigoInventarioDuplicadoError):
            self.service.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "DUP-01"})

        repo_mock = MagicMock(spec=IEjemplarRepository)
        repo_mock.obtener_por_codigo.return_value = None
        repo_mock.crear.side_effect = IntegrityError("Duplicate entry 'DUP-02' for key 'codigo_inventario'")
        servicio_conc = EjemplarService(ejemplar_repository=repo_mock, catalogo_client=self.catalogo_mock)
        with self.assertRaises(CodigoInventarioDuplicadoError):
            servicio_conc.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "DUP-02"})

    def test_integrity_error_ajeno_no_se_enmascara(self):
        repo_mock = MagicMock(spec=IEjemplarRepository)
        repo_mock.obtener_por_codigo.return_value = None
        repo_mock.crear.side_effect = IntegrityError("Check constraint violated")
        servicio = EjemplarService(ejemplar_repository=repo_mock, catalogo_client=self.catalogo_mock)
        with self.assertRaises(IntegrityError):
            servicio.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "ERR-01"})

    def test_validacion_codigos_y_estados_invalidos(self):
        for codigo in ("", "   ", None, "A" * 16):
            with self.subTest(codigo=codigo):
                with self.assertRaises(CodigoInventarioInvalidoError):
                    self.service.registrar_ejemplar({"libro_id": 7, "codigo_inventario": codigo})

        for estado in ("PRESTADO", "EXTRAVIADO"):
            with self.subTest(estado=estado):
                with self.assertRaises(EstadoEjemplarInvalidoError):
                    self.service.registrar_ejemplar({
                        "libro_id": 7,
                        "codigo_inventario": "EST-INV",
                        "estado": estado,
                    })

        self.catalogo_mock.obtener_libro.assert_not_called()

    def test_reactivacion_a_activo_y_mismo_estado_permitidos_sin_circulacion(self):
        for estado_inicial in (EstadoEjemplar.MANTENIMIENTO, EstadoEjemplar.BAJA):
            with self.subTest(estado_inicial=estado_inicial):
                ej, _ = self.service.registrar_ejemplar({
                    "libro_id": 7,
                    "codigo_inventario": f"REAC-{estado_inicial[:3]}",
                    "estado": estado_inicial,
                })
                mismo = self.service.cambiar_estado(ej.ejemplar_id, estado_inicial)
                self.assertEqual(mismo.estado, estado_inicial)

                actualizado = self.service.cambiar_estado(ej.ejemplar_id, EstadoEjemplar.ACTIVO)
                self.assertEqual(actualizado.estado, EstadoEjemplar.ACTIVO)

        ej_act, _ = self.service.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "SAME-ACT"})
        self.assertEqual(self.service.cambiar_estado(ej_act.ejemplar_id, EstadoEjemplar.ACTIVO).estado, EstadoEjemplar.ACTIVO)
        self.circulacion_mock.consultar_prestamos_activos.assert_not_called()

    def test_cambio_a_mantenimiento_y_baja_permitido_sin_prestamo_activo(self):
        ej, _ = self.service.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "OK-EST-01"})
        for estado in (EstadoEjemplar.MANTENIMIENTO, EstadoEjemplar.BAJA):
            with self.subTest(estado=estado):
                actualizado = self.service.cambiar_estado(ej.ejemplar_id, estado)
                self.assertEqual(actualizado.estado, estado)
                ej.refresh_from_db()
                self.assertEqual(ej.estado, estado)

    def test_cambio_a_mantenimiento_o_baja_rechazado_con_prestamo_activo_sin_mutar(self):
        ej, _ = self.service.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "PRES-01"})
        self.circulacion_mock.consultar_prestamos_activos.side_effect = (
            lambda ids: {pk: True for pk in ids}
        )
        for estado in (EstadoEjemplar.MANTENIMIENTO, EstadoEjemplar.BAJA):
            with self.subTest(estado=estado):
                with self.assertRaises(EjemplarConPrestamoActivoError):
                    self.service.cambiar_estado(ej.ejemplar_id, estado)
                ej.refresh_from_db()
                self.assertEqual(ej.estado, EstadoEjemplar.ACTIVO)

    def test_cambio_a_mantenimiento_o_baja_devuelve_503_si_circulacion_no_disponible(self):
        ej, _ = self.service.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "BLQ-01"})
        self.circulacion_mock.consultar_prestamos_activos.side_effect = CirculacionNoDisponible()
        for estado in (EstadoEjemplar.MANTENIMIENTO, EstadoEjemplar.BAJA):
            with self.subTest(estado=estado):
                with self.assertRaises(CirculacionNoDisponible):
                    self.service.cambiar_estado(ej.ejemplar_id, estado)
                ej.refresh_from_db()
                self.assertEqual(ej.estado, EstadoEjemplar.ACTIVO)

    def test_eliminar_ejemplar_bloqueado_por_circulacion(self):
        ej, _ = self.service.registrar_ejemplar({"libro_id": 7, "codigo_inventario": "DEL-01"})
        with self.assertRaises(OperacionDependienteCirculacionError):
            self.service.eliminar_ejemplar(ej.ejemplar_id)
        self.assertTrue(Ejemplar.objects.filter(pk=ej.ejemplar_id).exists())

    def test_obtener_y_cambiar_estado_inexistente_falla(self):
        with self.assertRaises(EjemplarNoEncontradoError):
            self.service.obtener_ejemplar(99999)
        with self.assertRaises(EjemplarNoEncontradoError):
            self.service.cambiar_estado(99999, EstadoEjemplar.ACTIVO)
