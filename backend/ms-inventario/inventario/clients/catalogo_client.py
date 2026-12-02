"""Cliente REST interno para consultar bibliografía en ms-catalogo.

Nunca accede directamente a db_catalogo ni importa modelos de Catálogo.
"""

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from rest_framework.exceptions import APIException


class CatalogoNoDisponible(APIException):
    status_code = 503
    default_detail = "El servicio de Catálogo no está disponible temporalmente."
    default_code = "catalogo_no_disponible"


class CatalogoClient:
    RUTA_RESOLVER_LIBROS = "/api/internal/libros/resolver/"
    MAX_LIBROS_POR_LOTE = 100

    def resolver_libros(self, libros_ids):
        """Resuelve libros por ID mediante POST /api/internal/libros/resolver/.

        Retorna {"libros": {libro_id: dict}, "no_encontrados": [int]}.
        """
        ids = list(dict.fromkeys(libros_ids))
        if any(type(pk) is not int or pk <= 0 for pk in ids):
            raise ValueError("Todos los libros_ids deben ser enteros positivos.")
        if not ids:
            return {"libros": {}, "no_encontrados": []}

        encontrados = {}
        no_encontrados = []
        for inicio in range(0, len(ids), self.MAX_LIBROS_POR_LOTE):
            lote = ids[inicio:inicio + self.MAX_LIBROS_POR_LOTE]
            respuesta = self._resolver_lote(lote)
            encontrados.update(respuesta["libros"])
            no_encontrados.extend(respuesta["no_encontrados"])

        return {
            "libros": encontrados,
            "no_encontrados": no_encontrados,
        }

    def _resolver_lote(self, ids):
        base = getattr(settings, "CATALOGO_INTERNAL_BASE_URL", "")
        clave = getattr(settings, "CATALOGO_INTERNAL_API_KEY", "")
        timeout = getattr(settings, "CATALOGO_HTTP_TIMEOUT_SECONDS", 3)

        if not (
            isinstance(base, str)
            and base.startswith(("http://", "https://"))
            and isinstance(clave, str)
            and len(clave) >= 16
            and type(timeout) in (float, int)
            and timeout > 0
        ):
            raise CatalogoNoDisponible("La configuración interna de Catálogo es inválida o está incompleta.")

        solicitud = Request(
            base.rstrip("/") + self.RUTA_RESOLVER_LIBROS,
            data=json.dumps({"libros_ids": ids}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-Internal-Service-Key": clave,
            },
            method="POST",
        )

        try:
            with urlopen(solicitud, timeout=timeout) as respuesta:
                if respuesta.status != 200:
                    raise CatalogoNoDisponible()
                contenido = respuesta.read(1024 * 1024 + 1)
                if len(contenido) > 1024 * 1024:
                    raise CatalogoNoDisponible()
            datos = json.loads(contenido.decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, UnicodeError):
            raise CatalogoNoDisponible() from None

        if (
            not isinstance(datos, dict)
            or not isinstance(datos.get("libros"), list)
            or not isinstance(datos.get("no_encontrados"), list)
        ):
            raise CatalogoNoDisponible()

        ids_solicitados = set(ids)
        encontrados = {}
        for entrada in datos["libros"]:
            if not isinstance(entrada, dict):
                raise CatalogoNoDisponible()
            libro_id = entrada.get("libro_id")
            titulo = entrada.get("titulo")
            isbn = entrada.get("isbn")
            fecha_publicacion = entrada.get("fecha_publicacion")
            if not (
                type(libro_id) is int
                and libro_id in ids_solicitados
                and libro_id not in encontrados
                and isinstance(titulo, str)
                and isinstance(isbn, str)
                and (fecha_publicacion is None or isinstance(fecha_publicacion, str))
            ):
                raise CatalogoNoDisponible()
            encontrados[libro_id] = {
                "libro_id": libro_id,
                "titulo": titulo,
                "isbn": isbn,
                "fecha_publicacion": fecha_publicacion,
            }

        faltantes = []
        vistos_faltantes = set()
        for pk in datos["no_encontrados"]:
            if (
                type(pk) is not int
                or pk not in ids_solicitados
                or pk in encontrados
                or pk in vistos_faltantes
            ):
                raise CatalogoNoDisponible()
            vistos_faltantes.add(pk)
            faltantes.append(pk)

        if set(encontrados) | vistos_faltantes != ids_solicitados:
            raise CatalogoNoDisponible()

        return {
            "libros": encontrados,
            "no_encontrados": faltantes,
        }
