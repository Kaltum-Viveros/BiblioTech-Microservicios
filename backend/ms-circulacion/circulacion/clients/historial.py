from django.conf import settings

from circulacion.clients import ServicioRemotoNoDisponible, obtener_referencia
from circulacion.clients.identidad_client import _usuario_remoto


def resolver_lotes(ids, servicio, recurso, validar, *, consulta=""):
    ids = list(dict.fromkeys(ids))
    base = getattr(settings, f"{servicio}_INTERNAL_BASE_URL")
    clave = getattr(settings, f"{servicio}_INTERNAL_API_KEY")
    timeout = getattr(settings, f"{servicio}_HTTP_TIMEOUT_SECONDS", 3)
    id_campo = {"usuarios": "usuario_id", "ejemplares": "ejemplar_id", "libros": "libro_id"}[recurso]
    resultado = {}

    for inicio in range(0, len(ids), 100):
        lote = ids[inicio:inicio + 100]
        datos = obtener_referencia(
            base, clave, f"/api/internal/{recurso}/resolver/{consulta}",
            payload={f"{recurso}_ids": lote}, timeout=timeout,
        )
        if not (
            isinstance(datos, dict)
            and isinstance(datos.get(recurso), list)
            and datos.get("no_encontrados") == []
        ):
            raise ServicioRemotoNoDisponible()

        esperados = set(lote)
        for entrada in datos[recurso]:
            if not isinstance(entrada, dict):
                raise ServicioRemotoNoDisponible()
            pk = entrada.get(id_campo)
            if type(pk) is not int or pk not in esperados or not validar(entrada):
                raise ServicioRemotoNoDisponible()
            esperados.remove(pk)
            resultado[pk] = entrada
        if esperados:
            raise ServicioRemotoNoDisponible()

    return resultado


def resolver_usuarios(ids, *, ficha=False):
    if not ficha:
        return resolver_lotes(ids, "IDENTIDAD", "usuarios", _usuario_remoto)

    def validar_ficha(entrada):
        return _usuario_remoto(entrada) and all(
            campo in entrada and (entrada[campo] is None or isinstance(entrada[campo], str))
            for campo in ("direccion", "telefono")
        )

    return resolver_lotes(ids, "IDENTIDAD", "usuarios", validar_ficha, consulta="?ficha=1")


def estado_ejemplar(entrada):
    estado = entrada.get("estado")
    if estado not in ("ACTIVO", "MANTENIMIENTO", "BAJA"):
        raise ServicioRemotoNoDisponible()
    return estado


def validar_ejemplar(entrada):
    return (
        type(entrada.get("libro_id")) is int and entrada["libro_id"] > 0
        and isinstance(entrada.get("codigo_inventario"), str)
    )


def resolver_ejemplares(ids):
    return resolver_lotes(ids, "INVENTARIO", "ejemplares", validar_ejemplar)


def validar_libro(entrada):
    return isinstance(entrada.get("titulo"), str) and isinstance(entrada.get("isbn"), str)


def resolver_libros(ids):
    return resolver_lotes(ids, "CATALOGO", "libros", validar_libro)
