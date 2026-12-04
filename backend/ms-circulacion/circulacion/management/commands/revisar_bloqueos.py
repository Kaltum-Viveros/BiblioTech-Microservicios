from django.core.management.base import BaseCommand

from circulacion.services import aplicar_bloqueos


class Command(BaseCommand):
    help = "Aplica los bloqueos por atraso según la fecha local de Circulación."

    def handle(self, *args, **options):
        aplicar_bloqueos()
        self.stdout.write("Revisión de bloqueos completada.")
