import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from django.conf import settings

class CirculacionTokenAuthentication(BaseAuthentication):
    def authenticate(self, request):
        partes=get_authorization_header(request).split()
        if not partes: return None
        if len(partes)!=2 or partes[0].lower()!=b"bearer": raise AuthenticationFailed("Formato de autorización inválido.")
        try:
            peticion=Request(settings.IDENTIDAD_INTERNAL_BASE_URL.rstrip("/")+"/api/internal/auth/validar/", data=json.dumps({"token":partes[1].decode()}).encode(), headers={"Content-Type":"application/json","X-Internal-Service-Key":settings.IDENTIDAD_INTERNAL_API_KEY}, method="POST")
            with urlopen(peticion, timeout=settings.IDENTIDAD_HTTP_TIMEOUT_SECONDS) as respuesta: usuario=json.loads(respuesta.read())
        except (HTTPError, URLError, ValueError, UnicodeError): raise AuthenticationFailed("Token inválido, expirado o revocado.") from None
        return usuario, partes[1].decode()
    def authenticate_header(self, request): return "Bearer"
