"""Pruebas unitarias aisladas para la seguridad de endpoints internos."""

from django.test import SimpleTestCase, override_settings
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from inventario.internal_permissions import IsInventarioInternalService


CLAVE_INTERNA_PRUEBA = "clave-interna-propia-inventario-pruebas-012345"


class VistaInternaAislada(APIView):
    authentication_classes = []
    permission_classes = [IsInventarioInternalService]

    def get(self, request):
        return Response({"estado": "ok"})


@override_settings(INVENTARIO_INTERNAL_API_KEY=CLAVE_INTERNA_PRUEBA)
class SeguridadInternaTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.vista = VistaInternaAislada.as_view()

    def test_clave_interna_valida_autoriza(self):
        solicitud = self.factory.get(
            "/api/internal/prueba/",
            HTTP_X_INTERNAL_SERVICE_KEY=CLAVE_INTERNA_PRUEBA,
        )
        respuesta = self.vista(solicitud)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data, {"estado": "ok"})

    def test_clave_interna_ausente_devuelve_403(self):
        solicitud = self.factory.get("/api/internal/prueba/")
        respuesta = self.vista(solicitud)
        self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(respuesta.data, {"detail": "Acceso interno no autorizado."})

    def test_clave_interna_incorrecta_devuelve_403(self):
        solicitud = self.factory.get(
            "/api/internal/prueba/",
            HTTP_X_INTERNAL_SERVICE_KEY="clave-incorrecta-0123456789",
        )
        respuesta = self.vista(solicitud)
        self.assertEqual(respuesta.status_code, 403)

    def test_token_bearer_no_sustituye_clave_interna(self):
        solicitud = self.factory.get(
            "/api/internal/prueba/",
            HTTP_AUTHORIZATION="Bearer token-usuario-cualquiera",
        )
        respuesta = self.vista(solicitud)
        self.assertEqual(respuesta.status_code, 403)

    def test_configuracion_insegura_o_vacia_siempre_rechaza_403(self):
        for clave_config in ("", "demasiado-corta", None):
            with self.subTest(clave_config=clave_config):
                with override_settings(INVENTARIO_INTERNAL_API_KEY=clave_config):
                    solicitud = self.factory.get(
                        "/api/internal/prueba/",
                        HTTP_X_INTERNAL_SERVICE_KEY=clave_config or "",
                    )
                    respuesta = self.vista(solicitud)
                    self.assertEqual(respuesta.status_code, 403)
