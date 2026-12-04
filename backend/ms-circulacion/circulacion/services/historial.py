import unicodedata

from django.db.models import Count, Q

from circulacion.clients import ServicioRemotoNoDisponible
from circulacion.clients.historial import resolver_ejemplares, resolver_libros, resolver_usuarios
from circulacion.models import Prestamo


def condiciones_estado(hoy):
    return {
        "en_prestamo": Q(fecha_devolucion__isnull=True, fecha_limite__gte=hoy),
        "vencidos": Q(fecha_devolucion__isnull=True, fecha_limite__lt=hoy),
        "devueltos": Q(fecha_devolucion__isnull=False),
    }


def resolver_bibliografia(ejemplares_ids):
    ejemplares = resolver_ejemplares(ejemplares_ids)
    libros = resolver_libros(ejemplar["libro_id"] for ejemplar in ejemplares.values())
    return ejemplares, libros


def estado_prestamo(prestamo, hoy):
    if prestamo.fecha_devolucion is not None:
        return "DEVUELTO", None
    dias = (prestamo.fecha_limite - hoy).days
    if dias < 0:
        return "VENCIDO", 0
    return "EN_PRESTAMO", dias


def texto_busqueda(texto):
    # Equivalente a la búsqueda sin distinción de mayúsculas ni acentos en MySQL.
    return "".join(
        caracter for caracter in unicodedata.normalize("NFKD", texto.casefold())
        if not unicodedata.combining(caracter)
    )


class ReferenciasHistorial:
    def __init__(self, usuarios_ids, ejemplares_ids, *, ficha_usuario=False):
        self.usuarios = resolver_usuarios(usuarios_ids, ficha=ficha_usuario)
        self.ejemplares, self.libros = resolver_bibliografia(ejemplares_ids)

    def coincidencias(self, termino, *, devoluciones=False):
        texto = texto_busqueda(termino)
        usuarios_ids = [
            pk for pk, usuario in self.usuarios.items()
            if any(texto in texto_busqueda(usuario[campo]) for campo in ("nombre", "email"))
        ]
        libros_ids = {
            pk for pk, libro in self.libros.items()
            if not devoluciones and any(texto in texto_busqueda(libro[campo]) for campo in ("titulo", "isbn"))
        }
        ejemplares_ids = [
            pk for pk, ejemplar in self.ejemplares.items()
            if ejemplar["libro_id"] in libros_ids
            or texto in texto_busqueda(ejemplar["codigo_inventario"])
        ]
        return usuarios_ids, ejemplares_ids

    def filtrar(self, prestamos, termino, *, devoluciones=False):
        usuarios_ids, ejemplares_ids = self.coincidencias(termino, devoluciones=devoluciones)
        condicion = Q(usuario_id__in=usuarios_ids) | Q(ejemplar_id__in=ejemplares_ids)
        es_folio = (
            termino.isascii() and termino.isdecimal() and len(termino) <= 10
            if devoluciones else termino.isdecimal() and len(termino) <= 9
        )
        if es_folio:
            condicion |= Q(prestamo_id=int(termino))
        return prestamos.filter(condicion)

    def referencias_prestamo(self, prestamo):
        try:
            usuario = self.usuarios[prestamo.usuario_id]
            ejemplar = self.ejemplares[prestamo.ejemplar_id]
        except KeyError as error:
            # Un registro concurrente puede incorporarse entre la búsqueda y la página.
            raise ServicioRemotoNoDisponible() from error
        return usuario, ejemplar, self.libros[ejemplar["libro_id"]]

    def representar(self, prestamo, hoy):
        usuario, ejemplar, libro = self.referencias_prestamo(prestamo)
        estado, restantes = estado_prestamo(prestamo, hoy)
        return {
            "prestamo_id": prestamo.pk,
            "usuario": {
                "usuario_id": usuario["usuario_id"],
                "nombre": usuario["nombre"],
                "email": usuario["email"],
                "rol": usuario["rol"]["nombre"],
            },
            "libro": {campo: libro[campo] for campo in ("libro_id", "titulo", "isbn")},
            "ejemplar": {campo: ejemplar[campo] for campo in ("ejemplar_id", "codigo_inventario")},
            "fecha_prestamo": prestamo.fecha_prestamo,
            "fecha_limite": prestamo.fecha_limite,
            "fecha_devolucion": prestamo.fecha_devolucion,
            "estado": estado,
            "dias_restantes": restantes,
        }


def consultar_historial(estado, termino, hoy, paginar):
    estados = condiciones_estado(hoy)
    prestamos = Prestamo.objects.order_by("-fecha_prestamo", "-prestamo_id")
    if estado != "todos":
        prestamos = prestamos.filter(estados[estado])

    if termino:
        candidatos = prestamos.order_by()
        referencias = ReferenciasHistorial(
            candidatos.values_list("usuario_id", flat=True).distinct(),
            candidatos.values_list("ejemplar_id", flat=True).distinct(),
        )
        prestamos = referencias.filtrar(prestamos, termino)

    pagina = paginar(prestamos)
    if not termino:
        referencias = ReferenciasHistorial(
            (prestamo.usuario_id for prestamo in pagina),
            (prestamo.ejemplar_id for prestamo in pagina),
        )

    resumen = Prestamo.objects.aggregate(
        total=Count("prestamo_id"),
        **{nombre: Count("prestamo_id", filter=condicion) for nombre, condicion in estados.items()},
    )
    return [referencias.representar(prestamo, hoy) for prestamo in pagina], resumen
