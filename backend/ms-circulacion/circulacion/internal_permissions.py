from django.conf import settings
from django.utils.crypto import constant_time_compare
from rest_framework.permissions import BasePermission

class IsCirculacionInternalService(BasePermission):
    def has_permission(self, request, view):
        key=request.headers.get("X-Internal-Service-Key", "")
        return len(key) >= 16 and constant_time_compare(key, settings.CIRCULACION_INTERNAL_API_KEY)
