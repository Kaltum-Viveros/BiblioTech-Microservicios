from django.core.management import call_command
from django.test import TestCase

from circulacion.models import Prestamo, Sancion


class DatosDemoTests(TestCase):
    def test_seed_es_idempotente_y_referencias_remotas_son_ids(self):
        call_command("seed_circulacion_demo", usuario_id=1, ejemplar_id=1, verbosity=0)
        call_command("seed_circulacion_demo", usuario_id=1, ejemplar_id=1, verbosity=0)

        self.assertEqual(Prestamo.objects.count(), 1)
        self.assertEqual(Sancion.objects.count(), 1)
        self.assertEqual(Prestamo.objects.get().ejemplar_id, 1)
        self.assertEqual(Prestamo.objects.get().usuario_id, 1)
