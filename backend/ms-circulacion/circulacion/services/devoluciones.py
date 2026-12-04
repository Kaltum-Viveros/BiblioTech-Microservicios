from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from circulacion.clients.historial import estado_ejemplar, resolver_ejemplares
from circulacion.models import ControlEjemplar, Prestamo, Sancion
from circulacion.serializers import PrestamoSerializer
from circulacion.services.historial import ReferenciasHistorial
from circulacion.services.prestamos import ErrorPrestamo, aplicar_bloqueos_lector, bloquear_lector


TARIFA_DIARIA = Decimal("5.00")


def estimar(prestamo, fecha):
    dias = max(0, (fecha - prestamo.fecha_limite).days)
    return dias, TARIFA_DIARIA * dias


def buscar_activos(termino, paginar):
    prestamos = Prestamo.objects.filter(fecha_devolucion__isnull=True)
    referencias = ReferenciasHistorial(
        prestamos.values_list("usuario_id", flat=True).distinct(),
        prestamos.values_list("ejemplar_id", flat=True).distinct(),
        ficha_usuario=True,
    )
    prestamos = referencias.filtrar(prestamos, termino, devoluciones=True)
    hoy = timezone.localdate()
    resultados = []
    for prestamo in paginar(prestamos.order_by("fecha_limite", "prestamo_id")):
        usuario, ejemplar, libro = referencias.referencias_prestamo(prestamo)
        dias, monto = estimar(prestamo, hoy)
        resultados.append({
            "prestamo": {
                **PrestamoSerializer(prestamo).data,
                "usuario": usuario,
                "ejemplar": {**ejemplar, "estado": estado_ejemplar(ejemplar), "libro": {
                    campo: libro[campo] for campo in ("libro_id", "titulo", "isbn")
                }},
            },
            "fecha_referencia": hoy,
            "dias_retraso": dias,
            "monto_multa": format(monto, ".2f"),
        })
    return resultados


def obtener_prestamo(prestamo_id):
    if prestamo_id <= 0:
        raise ErrorPrestamo("DATOS_DEVOLUCION_INVALIDOS", "prestamo_id debe ser un entero positivo.", 400)
    prestamo = Prestamo.objects.filter(pk=prestamo_id).first() if prestamo_id <= 2147483647 else None
    if prestamo is None:
        raise ErrorPrestamo("PRESTAMO_NO_ENCONTRADO", f"No existe un préstamo con ID {prestamo_id}.", 404)
    return prestamo


def comprobante(prestamo, sancion):
    dias, _ = estimar(prestamo, prestamo.fecha_devolucion)
    resultado = {
        "mensaje": (
            "Devolución registrada con retraso. Multa generada."
            if sancion else "Devolución registrada correctamente."
        ),
        "prestamo_id": prestamo.pk,
        "fecha_devolucion": prestamo.fecha_devolucion,
        "dias_retraso": dias,
        "monto_multa": format(sancion.monto if sancion else Decimal("0"), ".2f"),
        "sancion_generada": sancion is not None,
    }
    if sancion:
        resultado["sancion_id"] = sancion.pk
    return resultado


def consultar_devolucion(prestamo_id):
    prestamo = obtener_prestamo(prestamo_id)
    if prestamo.fecha_devolucion is None:
        raise ErrorPrestamo("DEVOLUCION_NO_ENCONTRADA", "El préstamo sigue abierto.", 404)
    sancion = prestamo.sanciones.filter(tipo="ECONOMICA").order_by("sancion_id").first()
    return comprobante(prestamo, sancion)


@transaction.atomic
def registrar_devolucion(prestamo_id):
    referencia = obtener_prestamo(prestamo_id)
    bloquear_lector(referencia.usuario_id)
    ControlEjemplar.objects.select_for_update().get_or_create(ejemplar_id=referencia.ejemplar_id)
    prestamo = Prestamo.objects.select_for_update().get(pk=prestamo_id)
    if prestamo.fecha_devolucion is not None:
        raise ErrorPrestamo("PRESTAMO_YA_DEVUELTO", "El préstamo ya tiene una devolución registrada.", 400)

    hoy = timezone.localdate()
    if hoy < prestamo.fecha_prestamo:
        raise ErrorPrestamo(
            "DATOS_DEVOLUCION_INVALIDOS",
            "La devolución no puede ser anterior a la fecha del préstamo.", 400,
        )

    dias, monto = estimar(prestamo, hoy)
    aplicar_bloqueos_lector(prestamo.usuario_id, hoy)
    prestamo.fecha_devolucion = hoy
    prestamo.ejemplar_activo_id = None
    prestamo.save(update_fields=["fecha_devolucion", "ejemplar_activo_id"])
    sancion = None
    if dias:
        sancion = Sancion.objects.create(prestamo=prestamo, tipo="ECONOMICA", monto=monto)
    return comprobante(prestamo, sancion), prestamo.ejemplar_id


def consultar_estado_ejemplar(ejemplar_id):
    return estado_ejemplar(resolver_ejemplares([ejemplar_id])[ejemplar_id])
