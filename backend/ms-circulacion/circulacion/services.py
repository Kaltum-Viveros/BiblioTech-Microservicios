from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from circulacion.clients import obtener_ejemplar, obtener_usuario
from circulacion.models import Prestamo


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

