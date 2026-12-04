
import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from django.conf import settings
from urllib.parse import urlencode

class ServicioRemotoNoDisponible(Exception): pass
def consultar_json(base_url, api_key, path):
    try:
        with urlopen(Request(f"{base_url.rstrip('/')}{path}", headers={"X-Internal-Service-Key": api_key}), timeout=3) as response:
            return json.loads(response.read().decode())
    except (HTTPError, URLError, TimeoutError, ValueError) as error:
        raise ServicioRemotoNoDisponible(str(error)) from error

def buscar_lectores(termino, limite=10):
    parametros = urlencode({
        "q": termino,
        "limite": limite,
    })

    datos = consultar_json(
        settings.IDENTIDAD_INTERNAL_BASE_URL,
        settings.IDENTIDAD_INTERNAL_API_KEY,
        f"/api/internal/lectores/?{parametros}",
    )

    if not isinstance(datos, dict):
        raise ServicioRemotoNoDisponible(
            "Respuesta de búsqueda inválida."
        )

    resultados = datos.get("results")
    cantidad = datos.get("count")

    if (
        not isinstance(resultados, list)
        or type(cantidad) is not int
        or cantidad != len(resultados)
        or cantidad > limite
    ):
        raise ServicioRemotoNoDisponible(
            "Respuesta de búsqueda inválida."
        )

    from circulacion.clients.identidad_client import (
        _usuario_remoto,
    )

    for usuario in resultados:
        lector = _usuario_remoto(usuario)
        if lector.rol.nombre.strip().casefold() not in {
            "estudiante",
            "docente",
        }:
            raise ServicioRemotoNoDisponible(
                "La búsqueda devolvió un rol no permitido."
            )

    return datos

class ReferenciaNoEncontrada(Exception):
    pass


def obtener_referencia(base, clave, ruta, detalle=None, *, payload=None, timeout=3):
    if not base.startswith(("http://", "https://")) or len(clave) < 16:
        raise ServicioRemotoNoDisponible()
    try:
        headers = {"X-Internal-Service-Key": clave}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode()
        solicitud = Request(base.rstrip("/") + ruta, data=data, headers=headers)
        with urlopen(solicitud, timeout=timeout) as respuesta:
            contenido = respuesta.read(1024 * 1024 + 1)
            if respuesta.status != 200 or len(contenido) > 1024 * 1024:
                raise ServicioRemotoNoDisponible()
            return json.loads(contenido)
    except HTTPError as error:
        if error.code == 404 and detalle is not None:
            try:
                datos = json.loads(error.read(1024))
            except (HTTPException, OSError, ValueError):
                datos = None
            if datos == {"detail": detalle}:
                raise ReferenciaNoEncontrada() from error
        raise ServicioRemotoNoDisponible() from error
    except (HTTPException, OSError, ValueError) as error:
        raise ServicioRemotoNoDisponible() from error


def obtener_lector(usuario_id):
    from circulacion.clients.identidad_client import _usuario_remoto

    datos = obtener_referencia(
        settings.IDENTIDAD_INTERNAL_BASE_URL, settings.IDENTIDAD_INTERNAL_API_KEY,
        f"/api/internal/usuarios/{usuario_id}/?ficha=1", "Usuario no encontrado.",
    )
    if _usuario_remoto(datos).usuario_id != usuario_id or any(
        campo not in datos or (datos[campo] is not None and not isinstance(datos[campo], str))
        for campo in ("direccion", "telefono")
    ):
        raise ServicioRemotoNoDisponible()
    return datos


def obtener_ficha(ejemplar_id, *, bloquear):
    ruta = f"/api/internal/ejemplares/{ejemplar_id}/ficha/"
    if bloquear:
        ruta += "?bloquear=1"
    datos = obtener_referencia(
        settings.INVENTARIO_INTERNAL_BASE_URL, settings.INVENTARIO_INTERNAL_API_KEY,
        ruta, "Ejemplar no encontrado.",
    )
    if not isinstance(datos, dict):
        raise ServicioRemotoNoDisponible()
    libro = datos.get("libro")
    if not (
        type(datos.get("ejemplar_id")) is int and datos["ejemplar_id"] == ejemplar_id
        and datos.get("estado") in ("ACTIVO", "MANTENIMIENTO", "BAJA")
        and isinstance(datos.get("codigo_inventario"), str)
        and type(datos.get("libro_id")) is int and datos["libro_id"] > 0
        and isinstance(libro, dict) and type(libro.get("libro_id")) is int
        and libro["libro_id"] == datos["libro_id"]
        and isinstance(libro.get("titulo"), str) and isinstance(libro.get("isbn"), str)
    ):
        raise ServicioRemotoNoDisponible()
    return datos
