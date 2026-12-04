from django.test import TestCase, override_settings

from inventario.models import Ejemplar


CLAVE = "clave-interna-de-prueba"
RUTA = "/api/internal/ejemplares/resolver/"


@override_settings(INVENTARIO_INTERNAL_API_KEY=CLAVE)
class ResolverEjemplaresTests(TestCase):
    def post(self, ids, **headers):
        return self.client.post(RUTA, {"ejemplares_ids": ids}, content_type="application/json", **headers)

    def test_resuelve_en_orden_deduplica_y_reporta_faltantes(self):
        copia = Ejemplar.objects.create(libro_id=17, codigo_inventario="INV-001", estado="BAJA")
        respuesta = self.post([999, copia.pk, copia.pk], HTTP_X_INTERNAL_SERVICE_KEY=CLAVE)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {
            "ejemplares": [{"ejemplar_id": copia.pk, "libro_id": 17, "codigo_inventario": "INV-001", "estado": "BAJA"}],
            "no_encontrados": [999],
        })

    def test_exige_clave_interna_y_limita_lotes(self):
        self.assertEqual(self.post([1]).status_code, 403)
        self.assertEqual(self.post([1], HTTP_X_INTERNAL_SERVICE_KEY="clave-interna-incorrecta").status_code, 403)
        for ids in ([], [0], list(range(1, 102))):
            self.assertEqual(self.post(ids, HTTP_X_INTERNAL_SERVICE_KEY=CLAVE).status_code, 400)
