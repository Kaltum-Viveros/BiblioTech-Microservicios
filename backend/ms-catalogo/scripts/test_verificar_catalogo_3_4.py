"""Pruebas aisladas del verificador CATA09: no necesitan Django, Docker ni red."""

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

MODULO = Path(__file__).with_name("verificar_catalogo_3_4.py")
spec = importlib.util.spec_from_file_location("cata09_verificador", MODULO)
app = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = app
spec.loader.exec_module(app)


class RespuestaHTTPFalsa:
    def __init__(self, status=200, contenido=b'{}'):
        self.status = status
        self.contenido = contenido

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self, cantidad):
        return self.contenido[:cantidad]


LIBRO_VALIDO = {
    "libro_id": 1, "titulo": "Libro de prueba", "isbn": "9780000000001",
    "autores": [{"autor_id": 3, "nombre": "Autora"}],
    "categorias": [{"categoria_id": 2, "nombre_categoria": "Categoría"}],
    "stock_total": 3, "stock_disponible": 1,
}


class DobleVerificador(app.Verificador):
    def __init__(self, **kwargs):
        super().__init__("http://gateway", "http://catalogo", **kwargs)
        self.solicitudes = []

    def _peticion(self, base, ruta, metodo="GET", token="", clave="", cuerpo=None):
        self.solicitudes.append((base, ruta, metodo, bool(token), bool(clave)))
        if ruta.startswith("/health/"):
            return app.Respuesta(200, {"status": "ok"})
        if base == self.gateway and ruta.startswith("/api/internal/"):
            return app.Respuesta(404)
        if base == self.catalogo and ruta.startswith("/api/internal/"):
            if not clave:
                return app.Respuesta(403)
            return app.Respuesta(200, {"libros": [{"libro_id": 1}], "no_encontrados": [2]})
        if not token:
            return app.Respuesta(401)
        if ruta == "/api/catalogo/filtros/":
            return app.Respuesta(200, {"autores": [], "categorias": []})
        if ruta == "/api/catalogo/?page_size=2":
            return app.Respuesta(503)
        if ruta.startswith("/api/catalogo/?solo_disponibles="):
            return app.Respuesta(503)
        if ruta == "/api/catalogo/999999999/":
            return app.Respuesta(404)
        if ruta == "/api/libros/" and token == "lector-secreto":
            return app.Respuesta(403)
        if ruta in ("/api/libros/", "/api/autores/", "/api/categorias/"):
            return app.Respuesta(200, {"count": 0, "next": None, "previous": None, "results": []})
        return app.Respuesta(500)


class ValidadoresTests(unittest.TestCase):
    def test_pagina_vacia_es_valida(self):
        valido, _ = app.validar_pagina({"count": 0, "next": None, "previous": None, "results": []})
        self.assertTrue(valido)

    def test_rechaza_count_booleano(self):
        valido, _ = app.validar_pagina({"count": True, "next": None, "previous": None, "results": []})
        self.assertFalse(valido)

    def test_rechaza_pagina_sin_metadatos(self):
        self.assertFalse(app.validar_pagina({"results": []})[0])

    def test_rechaza_resultados_superiores_a_count(self):
        self.assertFalse(app.validar_pagina({"count": 0, "next": None, "previous": None, "results": [{}]})[0])

    def test_rechaza_pagina_superior_al_limite(self):
        self.assertFalse(app.validar_pagina({"count": 3, "next": None, "previous": None,
                                              "results": [{}, {}, {}]}, 2)[0])

    def test_rechaza_enlaces_invalidos(self):
        self.assertFalse(app.validar_pagina({"count": 0, "next": 123, "previous": None, "results": []})[0])

    def test_libro_con_stock_valido(self):
        self.assertTrue(app.validar_libro(LIBRO_VALIDO)[0])

    def test_rechaza_stock_booleano(self):
        self.assertFalse(app.validar_libro({**LIBRO_VALIDO, "stock_total": True})[0])

    def test_rechaza_stock_disponible_superior_al_total(self):
        self.assertFalse(app.validar_libro({**LIBRO_VALIDO, "stock_disponible": 4})[0])

    def test_rechaza_relaciones_malformadas(self):
        self.assertFalse(app.validar_libro({**LIBRO_VALIDO, "autores": [{"nombre": "Sin id"}]})[0])

    def test_rechaza_libro_sin_stock(self):
        sin_stock = {k: v for k, v in LIBRO_VALIDO.items() if k != "stock_total"}
        self.assertFalse(app.validar_libro(sin_stock)[0])

    def test_filtros_vacios_validos(self):
        self.assertTrue(app.validar_filtros({"autores": [], "categorias": []})[0])

    def test_filtros_rechazan_id_booleano(self):
        self.assertFalse(app.validar_filtros({"autores": [{"autor_id": True, "nombre": "Mal"}], "categorias": []})[0])

    def test_resolucion_total_de_ids(self):
        self.assertTrue(app.validar_resolucion({"libros": [{"libro_id": 1}],
                                               "no_encontrados": [2]}, [1, 2])[0])

    def test_resolucion_rechaza_duplicados(self):
        self.assertFalse(app.validar_resolucion({"libros": [{"libro_id": 1}],
                                                "no_encontrados": [1, 2]}, [1, 2])[0])

    def test_resolucion_rechaza_ids_omitidos(self):
        self.assertFalse(app.validar_resolucion({"libros": [], "no_encontrados": [2]}, [1, 2])[0])

    def test_detalle_rechaza_libro_distinto(self):
        self.assertFalse(app.validar_detalle(LIBRO_VALIDO, 99)[0])


class TransporteTests(unittest.TestCase):
    def setUp(self):
        self.verificador = app.Verificador("http://gateway", "http://catalogo", clave_interna="clave")

    def test_json_valido(self):
        with patch.object(app, "urlopen", return_value=RespuestaHTTPFalsa(contenido=b'{"count":0}')):
            r = self.verificador._peticion(self.verificador.gateway, "/api/catalogo/")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.datos, {"count": 0})

    def test_http_error_conserva_estado_sin_mostrar_cuerpo(self):
        error = HTTPError("http://gateway", 403, "prohibido", {}, None)
        with patch.object(app, "urlopen", side_effect=error):
            r = self.verificador._peticion(self.verificador.gateway, "/api/catalogo/")
        self.assertEqual(r.status, 403)
        self.assertIsNone(r.datos)

    def test_error_de_red_sin_filtrar_detalles(self):
        with patch.object(app, "urlopen", side_effect=URLError("token-secreto")):
            r = self.verificador._peticion(self.verificador.gateway, "/api/catalogo/")
        self.assertIsNone(r.status)
        self.assertNotIn("token-secreto", r.problema)

    def test_rechaza_json_malformado(self):
        with patch.object(app, "urlopen", return_value=RespuestaHTTPFalsa(contenido=b'{invalido')):
            r = self.verificador._peticion(self.verificador.gateway, "/api/catalogo/")
        self.assertEqual(r.problema, "JSON inválido")

    def test_rechaza_respuesta_excesiva(self):
        with patch.object(app, "urlopen", return_value=RespuestaHTTPFalsa(contenido=b"x" * (app.MAX_BODY + 1))):
            r = self.verificador._peticion(self.verificador.gateway, "/api/catalogo/")
        self.assertIn("1 MiB", r.problema)

    def test_envia_clave_y_bearer_solo_en_cabeceras(self):
        with patch.object(app, "urlopen", return_value=RespuestaHTTPFalsa()) as abrir:
            self.verificador._peticion("http://catalogo", "/api/internal/libros/resolver/", metodo="POST",
                                       token="token-prueba", clave="clave-prueba", cuerpo={"libros_ids": [1]})
        solicitud = abrir.call_args.args[0]
        self.assertEqual(solicitud.get_header("Authorization"), "Bearer token-prueba")
        self.assertEqual(solicitud.get_header("X-internal-service-key"), "clave-prueba")
        self.assertEqual(json.loads(solicitud.data), {"libros_ids": [1]})


class IntegracionSimuladaTests(unittest.TestCase):
    def test_sin_tokens_las_integraciones_quedan_pendientes(self):
        r = DobleVerificador().ejecutar()
        self.assertEqual(r["resumen"][app.FALLO], 0)
        self.assertGreater(r["resumen"][app.PENDIENTE], 0)
        self.assertIn("lector_catalogo", [c["nombre"] for c in r["pruebas"]])

    def test_con_lector_circulacion_503_es_pendiente(self):
        r = DobleVerificador(lector="lector-secreto", bibliotecario="biblio-secreto",
                            clave_interna="clave").ejecutar()
        estados = {c["nombre"]: c["estado"] for c in r["pruebas"]}
        self.assertEqual(estados["lector_catalogo"], app.PENDIENTE)
        self.assertEqual(estados["lector_filtros"], app.PASO)
        self.assertEqual(estados["lector_sin_administracion"], app.PASO)
        self.assertEqual(estados["interno_resolver_con_clave"], app.PASO)
        self.assertEqual(estados["existencias_reales"], app.PENDIENTE)
        self.assertEqual(r["resumen"][app.FALLO], 0)

    def test_informe_nunca_contiene_credenciales(self):
        r = DobleVerificador(lector="lector-secreto", bibliotecario="biblio-secreto",
                            clave_interna="clave-super-secreta").ejecutar()
        reporte = json.dumps(r, ensure_ascii=False)
        for secreto in ("lector-secreto", "biblio-secreto", "clave-super-secreta"):
            self.assertNotIn(secreto, reporte)

    def test_no_hace_operaciones_de_escritura(self):
        verificador = DobleVerificador(lector="lector-secreto", bibliotecario="biblio-secreto",
                                      clave_interna="clave")
        verificador.ejecutar()
        self.assertEqual({metodo for _, _, metodo, _, _ in verificador.solicitudes}, {"GET", "POST"})
        self.assertEqual([ruta for _, ruta, metodo, _, _ in verificador.solicitudes if metodo == "POST"],
                         ["/api/internal/libros/resolver/", "/api/internal/libros/resolver/"])

    def test_error_de_contrato_se_reporta_fallo(self):
        v = DobleVerificador()
        valido = v._esperar("ejemplo", app.Respuesta(200, {"count": True, "next": None,
                                                              "previous": None, "results": []}),
                           200, app.validar_pagina)
        self.assertFalse(valido)
        self.assertEqual(v.informe()["resumen"][app.FALLO], 1)

    def test_timeout_se_reporta_fallo_no_aprobado(self):
        v = DobleVerificador()
        v._esperar("sin_red", app.Respuesta(None, problema="TimeoutError"), 200)
        self.assertEqual(v.informe()["resumen"][app.FALLO], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
