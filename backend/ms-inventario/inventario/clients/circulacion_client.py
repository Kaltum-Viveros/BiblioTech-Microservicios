"""Cliente REST interno para consultar préstamos activos en ms-circulacion.

Nunca accede a db_circulacion ni interpreta indisponibilidad como ausencia de préstamos.
"""

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from rest_framework.exceptions import APIException


class CirculacionNoDisponible(APIException):
    status_code = 503
    default_detail = "El servicio de Circulación no está disponible temporalmente."
    default_code = "circulacion_no_disponible"


class CirculacionClient:
    RUTA_PRESTAMOS_ACTIVOS = "/api/internal/prestamos/activos/consultar/"
    MAX_EJEMPLARES_POR_LOTE = 100

    def consultar_prestamos_activos(self, ejemplares_ids) -> dict[int, bool]:
        """Retorna {ejemplar_id: bool} por lote; exige cobertura total."""
        ids = list(dict.fromkeys(ejemplares_ids))
        if any(type(pk) is not int or pk <= 0 for pk in ids):
            raise ValueError("Todos los ejemplares_ids deben ser enteros positivos.")
        if not ids:
            return {}

        resultado = {}
        for inicio in range(0, len(ids), self.MAX_EJEMPLARES_POR_LOTE):
            lote = ids[inicio:inicio + self.MAX_EJEMPLARES_POR_LOTE]
            resultado.update(self._consultar_lote(lote))
        return resultado

    def verificar_cambio_estado(self, ejemplar_id):
        return self._consultar_lote(
            [ejemplar_id], ruta="/api/internal/prestamos/verificar-cambio-estado/",
        )[ejemplar_id]

    def _consultar_lote(self, ids, *, ruta=None) -> dict[int, bool]:
        base = getattr(settings, "CIRCULACION_INTERNAL_BASE_URL", "")
        clave = getattr(settings, "CIRCULACION_INTERNAL_API_KEY", "")
        timeout = getattr(settings, "CIRCULACION_HTTP_TIMEOUT_SECONDS", 3)

        if not (
            isinstance(base, str)
            and base.startswith(("http://", "https://"))
            and isinstance(clave, str)
            and len(clave) >= 16
            and type(timeout) in (int, float)
            and timeout > 0
        ):
            raise CirculacionNoDisponible(
                "La configuración interna de Circulación es inválida o está incompleta."
            )

        solicitud = Request(
            base.rstrip("/") + (ruta or self.RUTA_PRESTAMOS_ACTIVOS),
            data=json.dumps({"ejemplares_ids": ids}).encode("utf-8"),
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
                    raise CirculacionNoDisponible()
                contenido = respuesta.read(1024 * 1024 + 1)
                if len(contenido) > 1024 * 1024:
                    raise CirculacionNoDisponible()
            datos = json.loads(contenido.decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, UnicodeError):
            raise CirculacionNoDisponible() from None

        if not isinstance(datos, dict) or not isinstance(datos.get("prestamos_activos"), list):
            raise CirculacionNoDisponible()

        ids_solicitados = set(ids)
        resultado = {}
        for entrada in datos["prestamos_activos"]:
            if not isinstance(entrada, dict):
                raise CirculacionNoDisponible()
            ejemplar_id = entrada.get("ejemplar_id")
            tiene_prestamo = entrada.get("tiene_prestamo_activo")
            if not (
                type(ejemplar_id) is int
                and ejemplar_id in ids_solicitados
                and ejemplar_id not in resultado
                and type(tiene_prestamo) is bool
            ):
                raise CirculacionNoDisponible()
            resultado[ejemplar_id] = tiene_prestamo

        if set(resultado) != ids_solicitados:
            raise CirculacionNoDisponible()

        return resultado
