
from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from circulacion.services.prestamos import aplicar_bloqueos_lector, bloquear_lector, registrar_prestamo
from circulacion.models import Prestamo, Sancion
class RecursoNoDisponible(Exception): pass
@transaction.atomic
def registrar_devolucion(prestamo_id):
    usuario_id = Prestamo.objects.filter(prestamo_id=prestamo_id).values_list("usuario_id", flat=True).first()
    if usuario_id is None:
        raise RecursoNoDisponible("Préstamo no encontrado o ya devuelto.")
    bloquear_lector(usuario_id)
    prestamo = Prestamo.objects.select_for_update().filter(prestamo_id=prestamo_id, fecha_devolucion__isnull=True).first()
    if not prestamo: raise RecursoNoDisponible("Préstamo no encontrado o ya devuelto.")
    hoy = timezone.localdate()
    aplicar_bloqueos_lector(usuario_id, hoy)
    prestamo.fecha_devolucion = hoy
    prestamo.ejemplar_activo_id = None
    prestamo.save(update_fields=["fecha_devolucion", "ejemplar_activo_id"])
    if hoy > prestamo.fecha_limite: Sancion.objects.create(prestamo=prestamo, tipo="ECONOMICA", monto=Decimal((hoy-prestamo.fecha_limite).days*5))
    return prestamo
@transaction.atomic
def registrar_pago(sancion_id):
    sancion=Sancion.objects.filter(sancion_id=sancion_id,tipo="ECONOMICA",fecha_pago__isnull=True).first()
    if not sancion: raise RecursoNoDisponible("La sanción no admite pago.")
    sancion.fecha_pago=timezone.localdate(); sancion.save(update_fields=["fecha_pago"]); return sancion
def sanciones_personales(usuario_id): return Sancion.objects.filter(prestamo__usuario_id=usuario_id).select_related("prestamo").order_by("-sancion_id")
def aplicar_bloqueos(): return None
