from decimal import Decimal

from django.db.models import Count, Q, Sum

from circulacion.models import Prestamo, Sancion
from circulacion.services.historial import condiciones_estado as estados_prestamos
from circulacion.services.historial import estado_prestamo, resolver_bibliografia
from circulacion.services.prestamos import bloqueos_vigentes
from circulacion.services.sanciones import condiciones_estado as estados_sanciones


def ficha_bibliografica(ejemplar_id, ejemplares, libros):
    ejemplar = ejemplares[ejemplar_id]
    libro = libros[ejemplar["libro_id"]]
    return {
        "libro": {campo: libro[campo] for campo in ("libro_id", "titulo", "isbn")},
        "ejemplar": {campo: ejemplar[campo] for campo in ("ejemplar_id", "codigo_inventario")},
    }


def estado_cuenta(prestamos, sanciones, resumen, limite, hoy):
    activos = resumen["activos"]
    adeudos = sanciones.filter(fecha_pago__isnull=True, monto__gt=0).exists()
    bloqueos = bloqueos_vigentes(sanciones, prestamos.filter(fecha_devolucion__isnull=True), hoy)
    motivos = []
    if activos >= limite:
        motivos.append({
            "codigo": "LIMITE_PRESTAMOS",
            "mensaje": "Has alcanzado el límite de préstamos activos permitido para tu rol.",
        })
    if adeudos:
        motivos.append({
            "codigo": "ADEUDO_PENDIENTE",
            "mensaje": "Tienes un adeudo económico pendiente de pago registrado.",
        })
    if bloqueos:
        motivos.append({
            "codigo": "BLOQUEO_VIGENTE",
            "mensaje": "Tienes un bloqueo temporal vigente por retraso en la devolución.",
        })
    return {
        "limite_prestamos_activos": limite,
        "prestamos_activos": activos,
        "cupos_disponibles": max(limite - activos, 0),
        "adeudos_pendientes": adeudos,
        "bloqueo_vigente": bool(bloqueos),
        "bloqueos_vigentes": bloqueos,
        "puede_solicitar": not motivos,
        "motivos": motivos,
    }


def consultar_mis_prestamos(usuario_id, limite, filtro, hoy, paginar):
    prestamos = Prestamo.objects.filter(usuario_id=usuario_id)
    sanciones = Sancion.objects.filter(prestamo__usuario_id=usuario_id)
    estados = estados_prestamos(hoy)
    filtros = {
        "activos": Q(fecha_devolucion__isnull=True),
        "vencidos": estados["vencidos"],
        "devueltos": estados["devueltos"],
    }
    consulta = prestamos.filter(filtros[filtro]) if filtro != "todos" else prestamos
    pagina = paginar(consulta.order_by("-fecha_prestamo", "-prestamo_id"))
    ejemplares, libros = resolver_bibliografia(prestamo.ejemplar_id for prestamo in pagina)
    filas = []
    for prestamo in pagina:
        estado, restantes = estado_prestamo(prestamo, hoy)
        filas.append({
            "prestamo_id": prestamo.pk,
            **ficha_bibliografica(prestamo.ejemplar_id, ejemplares, libros),
            "fecha_prestamo": prestamo.fecha_prestamo,
            "fecha_limite": prestamo.fecha_limite,
            "fecha_devolucion": prestamo.fecha_devolucion,
            "estado": estado,
            "dias_restantes": restantes,
        })
    resumen = prestamos.aggregate(
        total=Count("prestamo_id"),
        **{nombre: Count("prestamo_id", filter=condicion) for nombre, condicion in filtros.items()},
    )
    return filas, resumen, estado_cuenta(prestamos, sanciones, resumen, limite, hoy)


def estado_sancion(sancion, hoy):
    if sancion.tipo == "ECONOMICA":
        return "PAGADA" if sancion.fecha_pago is not None else "PENDIENTE"
    inicio, fin = sancion.fecha_inicio_bloqueo, sancion.fecha_fin_bloqueo
    if inicio is not None and inicio > hoy:
        return "PROGRAMADO"
    if inicio is not None and fin is not None and inicio <= hoy <= fin:
        return "VIGENTE"
    return "CONCLUIDO"


def consultar_mis_sanciones(usuario_id, tipo, estado, hoy, paginar):
    sanciones = Sancion.objects.filter(prestamo__usuario_id=usuario_id)
    estados = estados_sanciones(hoy)
    filtros = {
        "pendientes": estados["pendiente"],
        "pagadas": estados["pagada"],
        "programados": Q(tipo="BLOQUEO", fecha_inicio_bloqueo__gt=hoy),
        "vigentes": estados["vigente"],
        "concluidos": estados["finalizada"],
    }
    consulta = sanciones.select_related("prestamo")
    if tipo != "todas":
        consulta = consulta.filter(tipo={"economicas": "ECONOMICA", "bloqueos": "BLOQUEO"}[tipo])
    if estado != "todos":
        consulta = consulta.filter(filtros[estado])

    pagina = paginar(consulta.order_by("-sancion_id"))
    ejemplares, libros = resolver_bibliografia(sancion.prestamo.ejemplar_id for sancion in pagina)
    filas = [
        {
            "sancion_id": sancion.pk,
            "prestamo_id": sancion.prestamo_id,
            **ficha_bibliografica(sancion.prestamo.ejemplar_id, ejemplares, libros),
            "tipo": sancion.tipo,
            "estado": estado_sancion(sancion, hoy),
            "monto": format(sancion.monto, ".2f") if sancion.monto is not None else None,
            "fecha_pago": sancion.fecha_pago,
            "fecha_inicio_bloqueo": sancion.fecha_inicio_bloqueo,
            "fecha_fin_bloqueo": sancion.fecha_fin_bloqueo,
        }
        for sancion in pagina
    ]
    resumen = sanciones.aggregate(
        total_sanciones=Count("sancion_id"),
        multas_pendientes=Count("sancion_id", filter=filtros["pendientes"]),
        monto_total_adeudado=Sum("monto", filter=filtros["pendientes"]),
        bloqueos_vigentes=Count("sancion_id", filter=filtros["vigentes"]),
    )
    resumen["monto_total_adeudado"] = format(resumen["monto_total_adeudado"] or Decimal("0"), ".2f")
    return filas, resumen
