"""Autorización de consumidores REST internos de Inventario.

La clave de servicio es propia de Inventario y distinta del token Bearer de usuario.
"""

from django.conf import settings
from django.utils.crypto import constant_time_compare
from rest_framework.permissions import BasePermission


class IsInventarioInternalService(BasePermission):
    message = "Acceso interno no autorizado."

    def has_permission(self, request, view):
        esperada = getattr(settings, "INVENTARIO_INTERNAL_API_KEY", "")
        recibida = request.headers.get("X-Internal-Service-Key", "")
        return (
            isinstance(esperada, str)
            and len(esperada) >= 16
            and isinstance(recibida, str)
            and bool(recibida)
            and constant_time_compare(recibida, esperada)
        )
