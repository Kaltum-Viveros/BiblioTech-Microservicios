import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings


class ServicioRemotoNoDisponible(Exception):
    pass


def consultar_json(base_url, api_key, path):
    request = Request(f"{base_url.rstrip('/')}{path}", headers={"X-Internal-Service-Key": api_key})
    try:
        with urlopen(request, timeout=3) as response:
            return json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, ValueError) as error:
        raise ServicioRemotoNoDisponible(str(error)) from error


def obtener_usuario(usuario_id):
    return consultar_json(settings.IDENTIDAD_INTERNAL_BASE_URL, settings.IDENTIDAD_INTERNAL_API_KEY, f"/api/internal/usuarios/{usuario_id}/")


def obtener_ejemplar(ejemplar_id):
    return consultar_json(settings.INVENTARIO_INTERNAL_BASE_URL, settings.INVENTARIO_INTERNAL_API_KEY, f"/api/internal/ejemplares/{ejemplar_id}/")

