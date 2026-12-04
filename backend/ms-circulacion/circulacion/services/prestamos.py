

import calendar
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from circulacion.clients import ReferenciaNoEncontrada, obtener_ficha, obtener_lector
from circulacion.models import ControlEjemplar, ControlLector, Prestamo, Sancion


class ErrorPrestamo(Exception):
    def __init__(self, codigo, mensaje, estado=409):
        super().__init__(mensaje)
        self.codigo = codigo
        self.estado = estado


def bloquear_lector(usuario_id):
    ControlLector.objects.select_for_update().get_or_create(usuario_id=usuario_id)


def intervalo_bloqueo(limite):
    anio = limite.year + (limite.month == 12)
    mes = limite.month % 12 + 1
    dia = min(limite.day, calendar.monthrange(anio, mes)[1])
    inicio = limite.replace(year=anio, month=mes, day=dia)
    return inicio, inicio + timedelta(days=29)


def aplicar_bloqueos_lector(usuario_id, hoy):
    # Los llamadores mantienen el bloqueo de ControlLector.
    candidatos = Prestamo.objects.filter(
        usuario_id=usuario_id, fecha_devolucion__isnull=True, fecha_limite__lt=hoy,
    ).exclude(sanciones__tipo="BLOQUEO")
    for prestamo in candidatos:
        inicio, fin = intervalo_bloqueo(prestamo.fecha_limite)
        if hoy >= inicio:
            Sancion.objects.create(
                prestamo=prestamo, tipo="BLOQUEO",
                fecha_inicio_bloqueo=inicio, fecha_fin_bloqueo=fin,
            )


def bloqueos_vigentes(sanciones, activos, hoy):
    bloqueos = {}
    for sancion in sanciones.filter(
        tipo="BLOQUEO", fecha_inicio_bloqueo__lte=hoy, fecha_fin_bloqueo__gte=hoy,
    ):
        bloqueos[sancion.prestamo_id] = (sancion.fecha_inicio_bloqueo, sancion.fecha_fin_bloqueo)

    for prestamo in activos.filter(fecha_limite__lt=hoy).exclude(sanciones__tipo="BLOQUEO"):
        inicio, fin = intervalo_bloqueo(prestamo.fecha_limite)
        if inicio <= hoy <= fin:
            bloqueos.setdefault(prestamo.prestamo_id, (inicio, fin))

    return [
        {
            "prestamo_id": pk,
            "motivo": "Retraso en la devolución de un préstamo.",
            "fecha_inicio": inicio,
            "fecha_fin": fin,
        }
        for pk, (inicio, fin) in sorted(bloqueos.items(), key=lambda item: (item[1][1], item[0]))
    ]


def evaluar_elegibilidad(*, usuario_id, ejemplar_id, bloquear=False):
    try:
        usuario = obtener_lector(usuario_id)
    except ReferenciaNoEncontrada as error:
        raise ErrorPrestamo("USUARIO_NO_ENCONTRADO", f"No existe un usuario con ID {usuario_id}.", 404) from error
    try:
        ejemplar = obtener_ficha(ejemplar_id, bloquear=bloquear)
    except ReferenciaNoEncontrada as error:
        raise ErrorPrestamo("EJEMPLAR_NO_ENCONTRADO", f"No existe un ejemplar con ID {ejemplar_id}.", 404) from error

    hoy = timezone.localdate()
    if bloquear:
        aplicar_bloqueos_lector(usuario_id, hoy)
    abiertos = Prestamo.objects.filter(fecha_devolucion__isnull=True)
    activos = abiertos.filter(usuario_id=usuario_id)
    cantidad = activos.count()
    sanciones = Sancion.objects.filter(prestamo__usuario_id=usuario_id)
    bloqueos = bloqueos_vigentes(sanciones, activos, hoy)
    rol = usuario["rol"]
    limite = rol["limite_prestamos_activos"]
    motivo = None

    if rol["nombre"].strip().casefold() not in {"estudiante", "docente"}:
        motivo = ("ROL_NO_HABILITADO", "Solo estudiantes y docentes pueden recibir préstamos.")
    elif ejemplar["estado"] != "ACTIVO":
        motivo = ("EJEMPLAR_NO_DISPONIBLE", "El ejemplar no está ACTIVO y no puede prestarse.")
    elif abiertos.filter(ejemplar_id=ejemplar_id).exists():
        motivo = ("EJEMPLAR_OCUPADO", "El ejemplar ya tiene un préstamo activo.")
    elif cantidad >= limite:
        motivo = ("LIMITE_PRESTAMOS", "El usuario alcanzó su límite de préstamos activos.")
    elif sanciones.filter(tipo__in=["ECONOMICA", "MULTA"], fecha_pago__isnull=True).exists():
        motivo = ("ADEUDO_PENDIENTE", "El usuario tiene multas pendientes de pago.")
    elif bloqueos:
        motivo = ("BLOQUEO_VIGENTE", "El usuario tiene un bloqueo temporal vigente.")

    return {
        "elegible": motivo is None,
        "motivos": [{"codigo": motivo[0], "mensaje": motivo[1]}] if motivo else [],
        "bloqueos_vigentes": bloqueos,
        "usuario": usuario,
        "ejemplar": ejemplar,
        "prestamos_activos": cantidad,
        "limite_prestamos_activos": limite,
        "fecha_prestamo": hoy,
        "fecha_limite": hoy + timedelta(days=30),
    }


def registrar_prestamo(*, usuario_id, ejemplar_id):
    with transaction.atomic():
        bloquear_lector(usuario_id)
        # El verificador de Inventario usa NOWAIT sobre esta misma clave.
        ControlEjemplar.objects.select_for_update().get_or_create(ejemplar_id=ejemplar_id)
        resultado = evaluar_elegibilidad(usuario_id=usuario_id, ejemplar_id=ejemplar_id, bloquear=True)
        if resultado["elegible"]:
            prestamo = Prestamo.objects.create(
                usuario_id=usuario_id, ejemplar_id=ejemplar_id, ejemplar_activo_id=ejemplar_id,
                fecha_prestamo=resultado["fecha_prestamo"], fecha_limite=resultado["fecha_limite"],
            )

    # Conservar los bloqueos aplicados aunque se rechace el préstamo.
    if not resultado["elegible"]:
        motivo = resultado["motivos"][0]
        raise ErrorPrestamo(motivo["codigo"], motivo["mensaje"])
    return prestamo, resultado["usuario"], resultado["ejemplar"]
