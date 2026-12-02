
from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from circulacion.clients import obtener_ejemplar, obtener_usuario
from circulacion.models import Prestamo, Sancion
class RecursoNoDisponible(Exception): pass
@transaction.atomic
def registrar_prestamo(*, usuario_id, ejemplar_id):
    usuario, ejemplar = obtener_usuario(usuario_id), obtener_ejemplar(ejemplar_id)
    if usuario.get("rol") not in {"ESTUDIANTE", "DOCENTE"} or ejemplar.get("estado") != "ACTIVO" or not ejemplar.get("disponible", False): raise RecursoNoDisponible("El préstamo no es elegible.")
    hoy = timezone.localdate(); return Prestamo.objects.create(usuario_id=usuario_id, ejemplar_id=ejemplar_id, ejemplar_activo_id=ejemplar_id, fecha_prestamo=hoy, fecha_limite=hoy + timedelta(days=30))
@transaction.atomic
def registrar_devolucion(prestamo_id):
    prestamo = Prestamo.objects.select_for_update().filter(prestamo_id=prestamo_id, fecha_devolucion__isnull=True).first()
    if not prestamo: raise RecursoNoDisponible("Préstamo no encontrado o ya devuelto.")
    hoy = timezone.localdate(); prestamo.fecha_devolucion=hoy; prestamo.ejemplar_activo_id=None; prestamo.save(update_fields=["fecha_devolucion", "ejemplar_activo_id"])
    if hoy > prestamo.fecha_limite: Sancion.objects.create(prestamo=prestamo, tipo="ECONOMICA", monto=Decimal((hoy-prestamo.fecha_limite).days*5))
    return prestamo
@transaction.atomic
def registrar_pago(sancion_id):
    sancion=Sancion.objects.filter(sancion_id=sancion_id,tipo="ECONOMICA",fecha_pago__isnull=True).first()
    if not sancion: raise RecursoNoDisponible("La sanción no admite pago.")
    sancion.fecha_pago=timezone.localdate(); sancion.save(update_fields=["fecha_pago"]); return sancion
def sanciones_personales(usuario_id): return Sancion.objects.filter(prestamo__usuario_id=usuario_id).select_related("prestamo").order_by("-sancion_id")
def aplicar_bloqueos(): return None
