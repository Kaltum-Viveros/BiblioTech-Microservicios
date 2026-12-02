"""Pruebas unitarias de autenticación Bearer y permisos por rol en Inventario."""

import json
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from django.test import SimpleTestCase, override_settings
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from inventario.permissions import IsBibliotecario


TEST_IDENTIDAD_KEY = "clave-interna-identidad-solo-para-pruebas-2026"


class VistaSoloAutenticado(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"usuario_id": request.user.usuario_id, "rol": request.user.rol.nombre})


class VistaBibliotecario(APIView):
    permission_classes = [IsAuthenticated, IsBibliotecario]

    def get(self, request):
        return Response({"usuario_id": request.user.usuario_id, "rol": request.user.rol.nombre})


class RespuestaFalsa:
    status = 200

    def __init__(self, datos):
        if isinstance(datos, (dict, list)):
            self.body = json.dumps(datos).encode("utf-8")
        else:
            self.body = datos

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self, _limite=-1):
        return self.body


def respuesta_identidad(rol="bibliotecario", valido=True):
    if not valido:
        return {"valido": False, "usuario": None, "expira_en": None}
    return {
        "valido": True,
        "usuario": {
            "usuario_id": 7,
            "nombre": "Persona de prueba",
            "email": "usuario@test.local",
            "rol": {
                "rol_id": 1,
                "nombre": rol,
                "limite_prestamos_activos": 5,
            },
        },
        "expira_en": "2026-12-03T12:00:00+00:00",
    }


@override_settings(
    IDENTIDAD_INTERNAL_API_KEY=TEST_IDENTIDAD_KEY,
    IDENTIDAD_INTERNAL_BASE_URL="http://ms-identidad:8000",
    IDENTIDAD_HTTP_TIMEOUT_SECONDS=3,
)
class AutenticacionPermisosTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()

    def consultar(self, vista=VistaBibliotecario, authorization="Bearer token-de-prueba", extra=None):
        cabeceras = dict(extra or {})
        if authorization is not None:
            cabeceras["HTTP_AUTHORIZATION"] = authorization
        return vista.as_view()(self.factory.get("/api/ejemplares/", **cabeceras))

    @patch("inventario.clients.identidad_client.urlopen")
    def test_bibliotecario_autorizado_con_bearer_valido(self, urlopen_mock):
        for rol in ("bibliotecario", "Bibliotecario", " BIBLIOTECARIO "):
            with self.subTest(rol=rol):
                urlopen_mock.return_value = RespuestaFalsa(respuesta_identidad(rol=rol))
                respuesta = self.consultar()
                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(respuesta.data["usuario_id"], 7)

        solicitud = urlopen_mock.call_args.args[0]
        self.assertEqual(solicitud.get_method(), "POST")
        self.assertEqual(solicitud.full_url, "http://ms-identidad:8000/api/internal/auth/validar/")
        self.assertEqual(json.loads(solicitud.data), {"token": "token-de-prueba"})
        self.assertEqual(solicitud.get_header("X-internal-service-key"), TEST_IDENTIDAD_KEY)
        self.assertEqual(urlopen_mock.call_args.kwargs["timeout"], 3)

    @patch("inventario.clients.identidad_client.urlopen")
    def test_ausencia_de_token_devuelve_401_sin_llamar_identidad(self, urlopen_mock):
        respuesta = self.consultar(authorization=None)
        self.assertEqual(respuesta.status_code, 401)
        self.assertEqual(respuesta["WWW-Authenticate"], "Bearer")
        urlopen_mock.assert_not_called()

    @patch("inventario.clients.identidad_client.urlopen")
    def test_clave_interna_no_autentica_rutas_bearer(self, urlopen_mock):
        respuesta = self.consultar(
            vista=VistaSoloAutenticado,
            authorization=None,
            extra={"HTTP_X_INTERNAL_SERVICE_KEY": TEST_IDENTIDAD_KEY},
        )
        self.assertEqual(respuesta.status_code, 401)
        urlopen_mock.assert_not_called()

    @patch("inventario.clients.identidad_client.urlopen")
    def test_token_bearer_malformado_o_esquema_distinto_devuelve_401(self, urlopen_mock):
        for cabecera in (
            "Basic dXNlcjpwYXNz",
            "Bearer",
            "Bearer uno dos",
            "Bearer " + "a" * 513,
            b"Bearer \xff\xfe",
        ):
            with self.subTest(cabecera=repr(cabecera)[:40]):
                respuesta = self.consultar(authorization=cabecera)
                self.assertEqual(respuesta.status_code, 401)
        urlopen_mock.assert_not_called()

    @patch("inventario.clients.identidad_client.urlopen")
    def test_token_invalido_expirado_o_revocado_devuelve_401(self, urlopen_mock):
        urlopen_mock.return_value = RespuestaFalsa(respuesta_identidad(valido=False))
        respuesta = self.consultar(vista=VistaSoloAutenticado)
        self.assertEqual(respuesta.status_code, 401)

    @patch("inventario.clients.identidad_client.urlopen")
    def test_estudiante_y_docente_sin_permisos_administrativos_403(self, urlopen_mock):
        for rol in ("estudiante", "docente", "ESTUDIANTE", "externo"):
            with self.subTest(rol=rol):
                urlopen_mock.return_value = RespuestaFalsa(respuesta_identidad(rol=rol))
                # En ruta autenticada genérica pasan (200), en administración son rechazados (403).
                self.assertEqual(self.consultar(vista=VistaSoloAutenticado).status_code, 200)
                self.assertEqual(self.consultar(vista=VistaBibliotecario).status_code, 403)

    @patch("inventario.clients.identidad_client.urlopen", side_effect=URLError("sin conexión"))
    def test_identidad_no_disponible_devuelve_503(self, _mock):
        self.assertEqual(self.consultar().status_code, 503)

    @patch("inventario.clients.identidad_client.urlopen", side_effect=TimeoutError("timeout"))
    def test_timeout_identidad_devuelve_503(self, _mock):
        self.assertEqual(self.consultar().status_code, 503)

    @patch("inventario.clients.identidad_client.urlopen")
    def test_http_error_de_identidad_devuelve_503(self, urlopen_mock):
        urlopen_mock.side_effect = HTTPError(
            "http://ms-identidad:8000/api/internal/auth/validar/",
            403,
            "Prohibido",
            None,
            None,
        )
        self.assertEqual(self.consultar().status_code, 503)

    @patch("inventario.clients.identidad_client.urlopen")
    def test_respuestas_invalidas_de_identidad_devuelven_503(self, urlopen_mock):
        malformadas = [
            b"no-json",
            {"valido": "true"},
            {"valido": True},
            {"valido": True, "expira_en": "", "usuario": respuesta_identidad()["usuario"]},
            {"valido": True, "expira_en": "2026-12-03T12:00:00+00:00", "usuario": None},
            {
                "valido": True,
                "expira_en": "2026-12-03T12:00:00+00:00",
                "usuario": {
                    "usuario_id": 0,
                    "nombre": "X",
                    "email": "x@x.local",
                    "rol": {"rol_id": 1, "nombre": "bibliotecario", "limite_prestamos_activos": 0},
                },
            },
            {
                "valido": True,
                "expira_en": "2026-12-03T12:00:00+00:00",
                "usuario": {
                    "usuario_id": 7,
                    "nombre": "X",
                    "email": "x@x.local",
                    "rol": "bibliotecario",
                },
            },
        ]
        for contenido in malformadas:
            with self.subTest(contenido=repr(contenido)[:60]):
                urlopen_mock.return_value = RespuestaFalsa(contenido)
                self.assertEqual(self.consultar().status_code, 503)

    @override_settings(IDENTIDAD_INTERNAL_API_KEY="corta")
    @patch("inventario.clients.identidad_client.urlopen")
    def test_clave_interna_identidad_insegura_no_consulta_red_y_devuelve_503(self, urlopen_mock):
        self.assertEqual(self.consultar().status_code, 503)
        urlopen_mock.assert_not_called()
