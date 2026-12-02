"""Pruebas automatizadas para seed_inventario_demo en base separada."""

import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import TestCase

from inventario.clients.catalogo_client import CatalogoNoDisponible
from inventario.management.commands.seed_inventario_demo import (
    TITULOS_CATALOGO_DEMO,
    isbn_catalogo_demo,
)
from inventario.models import Ejemplar, EstadoEjemplar


def construir_catalogo_falso_no_consecutivo():
    """Genera IDs reales simulados no consecutivos y distintos de 1..15."""
    libros = []
    por_id = {}
    for indice, titulo in enumerate(TITULOS_CATALOGO_DEMO, start=1):
        libro_id = 100 + indice * 7
        isbn = isbn_catalogo_demo(indice)
        registro = {
            "libro_id": libro_id,
            "titulo": titulo,
            "isbn": isbn,
            "fecha_publicacion": None,
        }
        libros.append(registro)
        por_id[libro_id] = registro
    return libros, por_id


class SeedInventarioDemoTests(TestCase):
    def _escribir_manifiesto(self, datos):
        archivo = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".json",
            delete=False,
            encoding="utf-8",
        )
        json.dump(datos, archivo)
        archivo.close()
        self.addCleanup(lambda: Path(archivo.name).unlink(missing_ok=True))
        return archivo.name

    def test_crea_24_ejemplares_con_ids_reales_no_consecutivos(self):
        manifiesto_datos, libros_por_id = construir_catalogo_falso_no_consecutivo()
        ruta = self._escribir_manifiesto(manifiesto_datos)

        salida = io.StringIO()
        with patch(
            "inventario.management.commands.seed_inventario_demo.CatalogoClient.resolver_libros",
            return_value={"libros": libros_por_id, "no_encontrados": []},
        ) as mock_resolver:
            call_command("seed_inventario_demo", catalogo_manifest=ruta, stdout=salida)

        mock_resolver.assert_called_once()
        self.assertEqual(Ejemplar.objects.count(), 24)

        codigos = list(Ejemplar.objects.values_list("codigo_inventario", flat=True))
        self.assertEqual(len(codigos), len(set(codigos)))
        self.assertTrue(all(len(c) <= 15 for c in codigos))

        estados = set(Ejemplar.objects.values_list("estado", flat=True))
        self.assertEqual(estados, {"ACTIVO", "MANTENIMIENTO", "BAJA"})
        self.assertNotIn("PRESTADO", estados)

        self.assertEqual(Ejemplar.objects.filter(estado=EstadoEjemplar.ACTIVO).count(), 12)
        self.assertEqual(Ejemplar.objects.filter(estado=EstadoEjemplar.MANTENIMIENTO).count(), 6)
        self.assertEqual(Ejemplar.objects.filter(estado=EstadoEjemplar.BAJA).count(), 6)

        # Libros 5, 10 y 15 permanecen sin ejemplares.
        ids_sin_copias = [100 + idx * 7 for idx in (5, 10, 15)]
        self.assertEqual(Ejemplar.objects.filter(libro_id__in=ids_sin_copias).count(), 0)

        # Asociaciones reales conservadas.
        id_libro_1 = 100 + 1 * 7
        self.assertEqual(Ejemplar.objects.filter(libro_id=id_libro_1).count(), 4)
        self.assertIn("24 ejemplares nuevos", salida.getvalue())

    def test_idempotencia_y_conservacion_de_registros_existentes(self):
        manifiesto_datos, libros_por_id = construir_catalogo_falso_no_consecutivo()
        ruta = self._escribir_manifiesto(manifiesto_datos)

        with patch(
            "inventario.management.commands.seed_inventario_demo.CatalogoClient.resolver_libros",
            return_value={"libros": libros_por_id, "no_encontrados": []},
        ):
            call_command("seed_inventario_demo", catalogo_manifest=ruta, stdout=io.StringIO())

            # Simulamos cambio operativo previo sobre un ejemplar existente.
            ejemplar_modificado = Ejemplar.objects.get(codigo_inventario="CATDEMO01-1")
            ejemplar_modificado.estado = EstadoEjemplar.BAJA
            ejemplar_modificado.save(update_fields=["estado"])

            segunda_salida = io.StringIO()
            call_command("seed_inventario_demo", catalogo_manifest=ruta, stdout=segunda_salida)

        self.assertEqual(Ejemplar.objects.count(), 24)
        ejemplar_modificado.refresh_from_db()
        self.assertEqual(ejemplar_modificado.estado, EstadoEjemplar.BAJA)
        self.assertIn("0 ejemplares nuevos, 24 omitidos", segunda_salida.getvalue())

    def test_falla_si_libro_no_existe_en_catalogo_remoto_sin_parciales(self):
        manifiesto_datos, libros_por_id = construir_catalogo_falso_no_consecutivo()
        id_faltante = 100 + 3 * 7
        incompleto = dict(libros_por_id)
        del incompleto[id_faltante]
        ruta = self._escribir_manifiesto(manifiesto_datos)

        with patch(
            "inventario.management.commands.seed_inventario_demo.CatalogoClient.resolver_libros",
            return_value={"libros": incompleto, "no_encontrados": [id_faltante]},
        ):
            with self.assertRaises(CommandError):
                call_command("seed_inventario_demo", catalogo_manifest=ruta)

        self.assertEqual(Ejemplar.objects.count(), 0)

    def test_falla_si_catalogo_devuelve_isbn_distinto_sin_parciales(self):
        manifiesto_datos, libros_por_id = construir_catalogo_falso_no_consecutivo()
        id_alterado = 100 + 2 * 7
        libros_por_id[id_alterado]["isbn"] = "9789999999999"
        ruta = self._escribir_manifiesto(manifiesto_datos)

        with patch(
            "inventario.management.commands.seed_inventario_demo.CatalogoClient.resolver_libros",
            return_value={"libros": libros_por_id, "no_encontrados": []},
        ):
            with self.assertRaises(CommandError):
                call_command("seed_inventario_demo", catalogo_manifest=ruta)

        self.assertEqual(Ejemplar.objects.count(), 0)

    def test_falla_si_manifiesto_incompleto(self):
        manifiesto_datos, _ = construir_catalogo_falso_no_consecutivo()
        ruta = self._escribir_manifiesto(manifiesto_datos[:-1])

        with patch(
            "inventario.management.commands.seed_inventario_demo.CatalogoClient.resolver_libros"
        ) as mock_resolver:
            with self.assertRaises(CommandError):
                call_command("seed_inventario_demo", catalogo_manifest=ruta)
            mock_resolver.assert_not_called()

        self.assertEqual(Ejemplar.objects.count(), 0)

    def test_falla_si_catalogo_no_disponible_sin_parciales(self):
        manifiesto_datos, _ = construir_catalogo_falso_no_consecutivo()
        ruta = self._escribir_manifiesto(manifiesto_datos)

        with patch(
            "inventario.management.commands.seed_inventario_demo.CatalogoClient.resolver_libros",
            side_effect=CatalogoNoDisponible("Catálogo caído"),
        ):
            with self.assertRaises(CommandError):
                call_command("seed_inventario_demo", catalogo_manifest=ruta)

        self.assertEqual(Ejemplar.objects.count(), 0)

    def test_conflicto_de_codigo_revierte_transaccion_sin_parciales(self):
        manifiesto_datos, libros_por_id = construir_catalogo_falso_no_consecutivo()
        ruta = self._escribir_manifiesto(manifiesto_datos)

        # Código correspondiente al libro 6 ya ocupado por otro libro_id distinto.
        conflicto = Ejemplar.objects.create(
            libro_id=9999,
            codigo_inventario="CATDEMO06-1",
            estado=EstadoEjemplar.ACTIVO,
        )

        with patch(
            "inventario.management.commands.seed_inventario_demo.CatalogoClient.resolver_libros",
            return_value={"libros": libros_por_id, "no_encontrados": []},
        ):
            with self.assertRaises(CommandError):
                call_command("seed_inventario_demo", catalogo_manifest=ruta)

        # No deben quedar ejemplares parciales de los libros 1..4 ni alterarse el existente.
        self.assertEqual(Ejemplar.objects.count(), 1)
        self.assertEqual(Ejemplar.objects.get(pk=conflicto.ejemplar_id).libro_id, 9999)

    def test_acepta_manifiesto_por_stdin(self):
        manifiesto_datos, libros_por_id = construir_catalogo_falso_no_consecutivo()
        payload = json.dumps({"libros": manifiesto_datos})

        with patch(
            "inventario.management.commands.seed_inventario_demo.CatalogoClient.resolver_libros",
            return_value={"libros": libros_por_id, "no_encontrados": []},
        ), patch("inventario.management.commands.seed_inventario_demo.sys.stdin", io.StringIO(payload)):
            call_command("seed_inventario_demo", catalogo_manifest="-", stdout=io.StringIO())

        self.assertEqual(Ejemplar.objects.count(), 24)
