from datetime import date, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand

from circulacion.models import Prestamo, Sancion


class Command(BaseCommand):
    help = "Crea datos de Circulación coherentes e idempotentes para desarrollo."

    def add_arguments(self, parser):
        parser.add_argument("--usuario-id", type=int, required=True)
        parser.add_argument("--ejemplar-id", type=int, required=True)
    def handle(self, *args, **options):
        prestamo, _ = Prestamo.objects.get_or_create(
            ejemplar_id=options["ejemplar_id"],
            usuario_id=options["usuario_id"],
            defaults={
                "fecha_prestamo": date.today() - timedelta(days=35),
                "fecha_limite": date.today() - timedelta(days=5),
            },
        )
        Sancion.objects.get_or_create(
            prestamo=prestamo,
            tipo="ECONOMICA",
            defaults={"monto": Decimal("25.00")},
        )
        self.stdout.write(self.style.SUCCESS("Datos demo de Circulación preparados."))

