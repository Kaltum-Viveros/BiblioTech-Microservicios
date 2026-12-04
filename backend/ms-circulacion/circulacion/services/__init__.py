
from django.db import transaction
from django.utils import timezone
from circulacion.services.prestamos import aplicar_bloqueos_lector, bloquear_lector, registrar_prestamo
from circulacion.models import Prestamo, Sancion
def sanciones_personales(usuario_id): return Sancion.objects.filter(prestamo__usuario_id=usuario_id).select_related("prestamo").order_by("-sancion_id")
def aplicar_bloqueos():
    hoy = timezone.localdate()
    lectores = Prestamo.objects.filter(
        fecha_devolucion__isnull=True, fecha_limite__lt=hoy,
    ).order_by().values_list("usuario_id", flat=True).distinct()
    for usuario_id in lectores:
        with transaction.atomic():
            bloquear_lector(usuario_id)
            aplicar_bloqueos_lector(usuario_id, hoy)
