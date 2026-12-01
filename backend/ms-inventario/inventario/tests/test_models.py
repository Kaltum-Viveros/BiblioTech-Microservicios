"""Pruebas del modelo Ejemplar distinguiendo validaciones Django y MySQL."""

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.test import TestCase

from inventario.models import Ejemplar, EstadoEjemplar


class EjemplarModelTests(TestCase):
    def test_solo_existe_ejemplar_en_inventario(self):
        modelos = {
            modelo.__name__
            for modelo in apps.get_app_config("inventario").get_models()
        }
        self.assertEqual(modelos, {"Ejemplar"})

    def test_independencia_respecto_a_catalogo_y_circulacion(self):
        campo_libro = Ejemplar._meta.get_field("libro_id")
        self.assertFalse(campo_libro.is_relation)
        self.assertIsNone(campo_libro.related_model)

        ejemplar = Ejemplar.objects.create(
            libro_id=999999,
            codigo_inventario="IND-999999-01",
        )
        recuperado = Ejemplar.objects.get(pk=ejemplar.ejemplar_id)
        self.assertEqual(recuperado.libro_id, 999999)

    def test_creacion_valida_y_estado_predeterminado_activo(self):
        ejemplar = Ejemplar(
            libro_id=7,
            codigo_inventario="INV007-01",
        )
        ejemplar.full_clean()
        ejemplar.save()

        self.assertIsNotNone(ejemplar.ejemplar_id)
        self.assertEqual(ejemplar.libro_id, 7)
        self.assertEqual(ejemplar.codigo_inventario, "INV007-01")
        self.assertEqual(ejemplar.estado, EstadoEjemplar.ACTIVO)
        self.assertEqual(str(ejemplar), "Ejemplar INV007-01 (ACTIVO)")

    def test_estados_fisicos_permitidos_sin_prestado(self):
        self.assertEqual(
            EstadoEjemplar.values,
            ["ACTIVO", "MANTENIMIENTO", "BAJA"],
        )
        self.assertNotIn("PRESTADO", EstadoEjemplar.values)

        for indice, estado in enumerate(EstadoEjemplar.values, start=1):
            with self.subTest(estado=estado):
                ejemplar = Ejemplar(
                    libro_id=10,
                    codigo_inventario=f"EST-{indice:02d}",
                    estado=estado,
                )
                ejemplar.full_clean()
                ejemplar.save()
                self.assertEqual(ejemplar.estado, estado)

    def test_django_rechaza_estado_prestado_e_invalido(self):
        for estado in ("PRESTADO", "EXTRAVIADO", ""):
            with self.subTest(estado=estado):
                ejemplar = Ejemplar(
                    libro_id=1,
                    codigo_inventario="DJ-EST-01",
                    estado=estado,
                )
                with self.assertRaises(ValidationError) as ctx:
                    ejemplar.full_clean()
                self.assertIn("estado", ctx.exception.message_dict)

    def test_mysql_rechaza_estado_prestado_e_invalido_mediante_check(self):
        for indice, estado in enumerate(("PRESTADO", "EXTRAVIADO", ""), start=1):
            with self.subTest(estado=estado):
                with self.assertRaises(DatabaseError):
                    with transaction.atomic():
                        Ejemplar.objects.create(
                            libro_id=1,
                            codigo_inventario=f"DB-EST-{indice:02d}",
                            estado=estado,
                        )

    def test_codigo_inventario_unico_en_django_y_mysql(self):
        Ejemplar.objects.create(
            libro_id=1,
            codigo_inventario="UNICO-001",
        )

        duplicado = Ejemplar(
            libro_id=2,
            codigo_inventario="UNICO-001",
        )
        with self.assertRaises(ValidationError) as ctx:
            duplicado.full_clean()
        self.assertIn("codigo_inventario", ctx.exception.message_dict)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Ejemplar.objects.create(
                    libro_id=2,
                    codigo_inventario="UNICO-001",
                )

    def test_codigo_inventario_longitud_maxima_15(self):
        codigo_limite = "A" * 15
        ejemplar = Ejemplar(libro_id=1, codigo_inventario=codigo_limite)
        ejemplar.full_clean()
        ejemplar.save()
        self.assertEqual(len(ejemplar.codigo_inventario), 15)

        excedido = Ejemplar(libro_id=1, codigo_inventario="A" * 16)
        with self.assertRaises(ValidationError) as ctx:
            excedido.full_clean()
        self.assertIn("codigo_inventario", ctx.exception.message_dict)

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                Ejemplar.objects.create(
                    libro_id=1,
                    codigo_inventario="A" * 16,
                )

    def test_codigo_inventario_vacio_o_espacios(self):
        for codigo in ("", "   "):
            with self.subTest(codigo=repr(codigo)):
                ejemplar = Ejemplar(libro_id=1, codigo_inventario=codigo)
                with self.assertRaises(ValidationError) as ctx:
                    ejemplar.full_clean()
                self.assertIn("codigo_inventario", ctx.exception.message_dict)

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                Ejemplar.objects.create(libro_id=1, codigo_inventario="")

    def test_libro_id_debe_ser_entero_positivo_en_django_y_mysql(self):
        for libro_invalido in (0, -1):
            with self.subTest(libro_id=libro_invalido):
                ejemplar = Ejemplar(
                    libro_id=libro_invalido,
                    codigo_inventario="LIB-INV-01",
                )
                with self.assertRaises(ValidationError) as ctx:
                    ejemplar.full_clean()
                self.assertIn("libro_id", ctx.exception.message_dict)

                with self.assertRaises(DatabaseError):
                    with transaction.atomic():
                        Ejemplar.objects.create(
                            libro_id=libro_invalido,
                            codigo_inventario="LIB-DB-01",
                        )

    def test_conserva_ejemplar_id_explicito(self):
        ejemplar = Ejemplar.objects.create(
            ejemplar_id=1500,
            libro_id=5,
            codigo_inventario="EXP-1500",
        )
        self.assertEqual(Ejemplar._meta.pk.name, "ejemplar_id")
        self.assertEqual(Ejemplar.objects.get(pk=1500), ejemplar)
