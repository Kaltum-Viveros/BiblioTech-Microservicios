
import json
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
def obtener_usuario(usuario_id): return consultar_json(settings.IDENTIDAD_INTERNAL_BASE_URL, settings.IDENTIDAD_INTERNAL_API_KEY, f"/api/internal/usuarios/{usuario_id}/")
def obtener_ejemplar(ejemplar_id): return consultar_json(settings.INVENTARIO_INTERNAL_BASE_URL, settings.INVENTARIO_INTERNAL_API_KEY, f"/api/internal/ejemplares/{ejemplar_id}/")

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