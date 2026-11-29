from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from circulacion.clients import obtener_ejemplar, obtener_usuario
from circulacion.models import Prestamo
from circulacion.models import Sancion


class RecursoNoDisponible(Exception):
    pass


@transaction.atomic
def registrar_prestamo(*, usuario_id, ejemplar_id):
    usuario = obtener_usuario(usuario_id)
    ejemplar = obtener_ejemplar(ejemplar_id)
    if usuario.get("rol") not in {"ESTUDIANTE", "DOCENTE"}:
        raise RecursoNoDisponible("El usuario no es elegible para préstamo.")
    if ejemplar.get("estado") != "ACTIVO" or not ejemplar.get("disponible", False):
        raise RecursoNoDisponible("El ejemplar no está disponible.")
    hoy = timezone.localdate()
    return Prestamo.objects.create(usuario_id=usuario_id, ejemplar_id=ejemplar_id, fecha_prestamo=hoy, fecha_limite=hoy + timedelta(days=30))


@transaction.atomic
def registrar_devolucion(prestamo_id):
    prestamo = Prestamo.objects.select_for_update().filter(prestamo_id=prestamo_id).first()
    if prestamo is None:
        raise RecursoNoDisponible("Préstamo no encontrado.")
    if prestamo.fecha_devolucion is not None:
        raise RecursoNoDisponible("El préstamo ya fue devuelto.")
    hoy = timezone.localdate()
    prestamo.fecha_devolucion = hoy
    prestamo.save(update_fields=["fecha_devolucion"])
    retraso = max((hoy - prestamo.fecha_limite).days, 0)
    if retraso:
        Sancion.objects.create(prestamo=prestamo, tipo="ECONOMICA", monto=Decimal(retraso * 5))
    return prestamo


@transaction.atomic
def registrar_pago(sancion_id):
    sancion = Sancion.objects.filter(sancion_id=sancion_id, tipo="ECONOMICA").first()
    if sancion is None or sancion.fecha_pago is not None:
        raise RecursoNoDisponible("La sanción no admite pago.")
    sancion.fecha_pago = timezone.localdate()
    sancion.save(update_fields=["fecha_pago"])
    return sancion


def sanciones_personales(usuario_id):
    return Sancion.objects.filter(prestamo__usuario_id=usuario_id).select_related("prestamo").order_by("-sancion_id")


@transaction.atomic
def aplicar_bloqueos():
    hoy = timezone.localdate()
    for prestamo in Prestamo.objects.select_for_update().filter(fecha_devolucion__isnull=True, fecha_limite__lt=hoy - timedelta(days=30)):
        Sancion.objects.get_or_create(prestamo=prestamo, tipo="BLOQUEO", defaults={"fecha_inicio_bloqueo": hoy, "fecha_fin_bloqueo": hoy + timedelta(days=29)})

