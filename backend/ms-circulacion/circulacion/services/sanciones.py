from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import APIException

from circulacion.models import Sancion
from circulacion.services.historial import ReferenciasHistorial
from circulacion.services.prestamos import bloquear_lector


class ErrorSancion(APIException):
    def __init__(self, codigo, mensaje, estado=400):
        self.status_code = estado
        super().__init__({"codigo": codigo, "detail": mensaje})


def condiciones_estado(hoy):
    return {
        "pendiente": Q(tipo="ECONOMICA", fecha_pago__isnull=True),
        "pagada": Q(tipo="ECONOMICA", fecha_pago__isnull=False),
        "vigente": Q(tipo="BLOQUEO", fecha_inicio_bloqueo__lte=hoy, fecha_fin_bloqueo__gte=hoy),
        "finalizada": Q(tipo="BLOQUEO", fecha_fin_bloqueo__lt=hoy),
    }


def referencias_sanciones(sanciones):
    return ReferenciasHistorial(
        (sancion.prestamo.usuario_id for sancion in sanciones),
        (sancion.prestamo.ejemplar_id for sancion in sanciones),
    )


def representar_sancion(sancion, hoy, referencias):
    prestamo = sancion.prestamo
    usuario, ejemplar, libro = referencias.referencias_prestamo(prestamo)
    if sancion.tipo == "ECONOMICA":
        estado = "PAGADA" if sancion.fecha_pago else "PENDIENTE"
    else:
        # El contrato administrativo usa dos etiquetas para bloqueos.
        # El filtro y el indicador sí exigen que el bloqueo haya empezado.
        estado = "FINALIZADA" if sancion.fecha_fin_bloqueo is not None and sancion.fecha_fin_bloqueo < hoy else "VIGENTE"
    return {
        "sancion_id": sancion.pk,
        "tipo": sancion.tipo,
        "monto": format(sancion.monto, ".2f") if sancion.monto is not None else None,
        "fecha_pago": sancion.fecha_pago,
        "fecha_inicio_bloqueo": sancion.fecha_inicio_bloqueo,
        "fecha_fin_bloqueo": sancion.fecha_fin_bloqueo,
        "estado": estado,
        "prestamo": {
            "prestamo_id": prestamo.pk,
            "fecha_prestamo": prestamo.fecha_prestamo,
            "fecha_limite": prestamo.fecha_limite,
            "fecha_devolucion": prestamo.fecha_devolucion,
            "usuario": {campo: usuario[campo] for campo in ("usuario_id", "nombre", "email")},
            "ejemplar": {
                "ejemplar_id": ejemplar["ejemplar_id"],
                "codigo_inventario": ejemplar["codigo_inventario"],
                "libro": {campo: libro[campo] for campo in ("libro_id", "titulo", "isbn")},
            },
        },
    }


def listar_administrativas(*, termino, tipo, estado, paginar):
    hoy = timezone.localdate()
    estados = condiciones_estado(hoy)
    sanciones = Sancion.objects.select_related("prestamo").order_by("-sancion_id")
    if tipo != "todos":
        sanciones = sanciones.filter(tipo=tipo)
    if estado != "todos":
        sanciones = sanciones.filter(estados[estado])
    if termino:
        candidatos = sanciones.order_by()
        referencias = ReferenciasHistorial(
            candidatos.values_list("prestamo__usuario_id", flat=True).distinct(),
            candidatos.values_list("prestamo__ejemplar_id", flat=True).distinct(),
        )
        lectores, ejemplares = referencias.coincidencias(termino)
        sanciones = sanciones.filter(
            Q(prestamo__usuario_id__in=lectores) | Q(prestamo__ejemplar_id__in=ejemplares)
            | Q(sancion_id__icontains=termino) | Q(prestamo__prestamo_id__icontains=termino)
        )

    pagina = paginar(sanciones)
    if not termino:
        referencias = referencias_sanciones(pagina)
    resumen = sanciones.aggregate(
        multas_pendientes=Count("sancion_id", filter=estados["pendiente"]),
        monto_pendiente=Sum("monto", filter=estados["pendiente"]),
        bloqueos_vigentes=Count("sancion_id", filter=estados["vigente"]),
    )
    resumen["monto_pendiente"] = format(resumen["monto_pendiente"] or Decimal("0"), ".2f")
    return [representar_sancion(sancion, hoy, referencias) for sancion in pagina], resumen


def obtener_sancion(sancion_id, *, bloquear=False):
    consulta = Sancion.objects.select_related("prestamo")
    if bloquear:
        consulta = consulta.select_for_update()
    sancion = consulta.filter(pk=sancion_id).first() if 0 < sancion_id <= 2147483647 else None
    if sancion is None:
        raise ErrorSancion("SANCION_NO_ENCONTRADA", "La sanción solicitada no existe.", 404)
    return sancion


def validar_pago(sancion):
    if sancion.tipo != "ECONOMICA" or sancion.monto is None or sancion.monto <= 0:
        raise ErrorSancion("SANCION_PAGO_NO_PERMITIDO", "Solo las multas económicas pueden liquidarse en caja.")
    if sancion.fecha_pago is not None:
        raise ErrorSancion("SANCION_YA_PAGADA", "La multa seleccionada ya tiene un pago registrado.")


def registrar_pago(sancion_id):
    referencia = obtener_sancion(sancion_id)
    validar_pago(referencia)
    # Resolver la respuesta antes de cobrar y sin mantener bloqueos durante HTTP.
    referencias = referencias_sanciones([referencia])
    with transaction.atomic():
        bloquear_lector(referencia.prestamo.usuario_id)
        sancion = obtener_sancion(sancion_id, bloquear=True)
        validar_pago(sancion)
        hoy = timezone.localdate()
        sancion.fecha_pago = hoy
        resultado = representar_sancion(sancion, hoy, referencias)
        sancion.save(update_fields=["fecha_pago"])
    return resultado
