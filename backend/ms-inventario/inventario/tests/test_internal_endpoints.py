"""Pruebas de endpoints internos de Inventario (disponibilidad y existencias)."""

from unittest.mock import patch

from django.test import override_settings
from rest_framework.test import APITestCase

from inventario.clients.circulacion_client import CirculacionNoDisponible
from inventario.models import Ejemplar, EstadoEjemplar


CLAVE_INTERNA_INV = "clave-interna-inventario-pruebas-0123456789"


@override_settings(INVENTARIO_INTERNAL_API_KEY=CLAVE_INTERNA_INV)
class InventarioEndpointsInternosTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ej_activo_libre = Ejemplar.objects.create(
            libro_id=1, codigo_inventario="INT-ACT-1", estado=EstadoEjemplar.ACTIVO
        )
        cls.ej_activo_prestado = Ejemplar.objects.create(
            libro_id=1, codigo_inventario="INT-ACT-2", estado=EstadoEjemplar.ACTIVO
        )
        cls.ej_mant = Ejemplar.objects.create(
            libro_id=1, codigo_inventario="INT-MNT-1", estado=EstadoEjemplar.MANTENIMIENTO
        )
        cls.ej_baja = Ejemplar.objects.create(
            libro_id=1, codigo_inventario="INT-BAJ-1", estado=EstadoEjemplar.BAJA
        )
        cls.ej_l2_baja = Ejemplar.objects.create(
            libro_id=2, codigo_inventario="INT-L2-BAJ", estado=EstadoEjemplar.BAJA
        )

    def setUp(self):
        self.client.credentials(HTTP_X_INTERNAL_SERVICE_KEY=CLAVE_INTERNA_INV)

    # --- 1. Seguridad interna ---

    def test_rutas_internas_rechazan_clave_ausente_incorrecta_o_bearer(self):
        self.client.credentials()
        self.assertEqual(self.client.get(f"/api/internal/ejemplares/{self.ej_activo_libre.pk}/").status_code, 403)
        self.assertEqual(self.client.post("/api/internal/existencias/consultar/", {"libros_ids": [1]}, format="json").status_code, 403)

        self.client.credentials(HTTP_X_INTERNAL_SERVICE_KEY="incorrecta")
        self.assertEqual(self.client.get(f"/api/internal/ejemplares/{self.ej_activo_libre.pk}/").status_code, 403)

        self.client.credentials(HTTP_AUTHORIZATION="Bearer token-usuario")
        self.assertEqual(self.client.get(f"/api/internal/ejemplares/{self.ej_activo_libre.pk}/").status_code, 403)

    def test_metodos_no_permitidos_devuelven_405(self):
        self.assertEqual(
            self.client.post(f"/api/internal/ejemplares/{self.ej_activo_libre.pk}/", {}, format="json").status_code,
            405,
        )
        self.assertEqual(self.client.get("/api/internal/existencias/consultar/").status_code, 405)

    # --- 2. GET /api/internal/ejemplares/{ejemplar_id}/ ---

    def test_detalle_interno_activo_sin_y_con_prestamo(self):
        with patch(
            "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos",
            return_value={self.ej_activo_libre.pk: False},
        ):
            r_libre = self.client.get(f"/api/internal/ejemplares/{self.ej_activo_libre.pk}/")
        self.assertEqual(r_libre.status_code, 200)
        self.assertEqual(
            r_libre.data,
            {"ejemplar_id": self.ej_activo_libre.pk, "estado": "ACTIVO", "disponible": True},
        )

        with patch(
            "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos",
            return_value={self.ej_activo_prestado.pk: True},
        ):
            r_prest = self.client.get(f"/api/internal/ejemplares/{self.ej_activo_prestado.pk}/")
        self.assertEqual(r_prest.status_code, 200)
        self.assertEqual(
            r_prest.data,
            {"ejemplar_id": self.ej_activo_prestado.pk, "estado": "ACTIVO", "disponible": False},
        )

    def test_detalle_interno_mantenimiento_y_baja_no_disponibles_sin_consultar_circulacion(self):
        with patch(
            "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos"
        ) as mock_circ:
            r_m = self.client.get(f"/api/internal/ejemplares/{self.ej_mant.pk}/")
            r_b = self.client.get(f"/api/internal/ejemplares/{self.ej_baja.pk}/")
        mock_circ.assert_not_called()
        self.assertEqual(r_m.status_code, 200)
        self.assertEqual(r_m.data["disponible"], False)
        self.assertEqual(r_b.status_code, 200)
        self.assertEqual(r_b.data["disponible"], False)

    def test_detalle_interno_inexistente_devuelve_404(self):
        r = self.client.get("/api/internal/ejemplares/999999/")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.data, {"detail": "Ejemplar no encontrado."})

    def test_detalle_interno_activo_falla_503_si_circulacion_no_disponible(self):
        with patch(
            "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos",
            side_effect=CirculacionNoDisponible(),
        ):
            r = self.client.get(f"/api/internal/ejemplares/{self.ej_activo_libre.pk}/")
        self.assertEqual(r.status_code, 503)

    # --- 3. POST /api/internal/existencias/consultar/ ---

    def test_existencias_lote_calcula_totales_disponibles_y_ceros(self):
        with patch(
            "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos",
            return_value={
                self.ej_activo_libre.pk: False,
                self.ej_activo_prestado.pk: True,
            },
        ) as mock_circ:
            r = self.client.post(
                "/api/internal/existencias/consultar/",
                {"libros_ids": [99, 1, 2, 1]},
                format="json",
            )
        self.assertEqual(r.status_code, 200)
        # Una sola llamada por lote para todos los ejemplares ACTIVOS.
        mock_circ.assert_called_once()
        self.assertEqual(
            r.data,
            {
                "existencias": [
                    {"libro_id": 99, "stock_total": 0, "stock_disponible": 0},
                    {"libro_id": 1, "stock_total": 3, "stock_disponible": 1},
                    {"libro_id": 2, "stock_total": 0, "stock_disponible": 0},
                ]
            },
        )

    def test_existencias_falla_503_si_circulacion_no_disponible_con_activos(self):
        with patch(
            "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos",
            side_effect=CirculacionNoDisponible(),
        ):
            r = self.client.post(
                "/api/internal/existencias/consultar/",
                {"libros_ids": [1]},
                format="json",
            )
        self.assertEqual(r.status_code, 503)

    def test_existencias_solo_mantenimiento_y_solo_baja_no_consultan_circulacion(self):
        Ejemplar.objects.create(
            libro_id=3, codigo_inventario="INT-L3-MNT-1", estado=EstadoEjemplar.MANTENIMIENTO
        )
        Ejemplar.objects.create(
            libro_id=3, codigo_inventario="INT-L3-MNT-2", estado=EstadoEjemplar.MANTENIMIENTO
        )
        with patch(
            "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos"
        ) as mock_circ:
            r = self.client.post(
                "/api/internal/existencias/consultar/",
                {"libros_ids": [2, 3, 99]},
                format="json",
            )
        mock_circ.assert_not_called()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            r.data,
            {
                "existencias": [
                    {"libro_id": 2, "stock_total": 0, "stock_disponible": 0},
                    {"libro_id": 3, "stock_total": 2, "stock_disponible": 0},
                    {"libro_id": 99, "stock_total": 0, "stock_disponible": 0},
                ]
            },
        )

    def test_existencias_rechaza_solicitudes_invalidas_con_400(self):
        invalidos = [
            {},
            {"libros_ids": []},
            {"libros_ids": list(range(1, 102))},
            {"libros_ids": [0]},
            {"libros_ids": [-1]},
            {"libros_ids": ["abc"]},
            {"libros_ids": [True]},
        ]
        for payload in invalidos:
            with self.subTest(payload=payload):
                r = self.client.post(
                    "/api/internal/existencias/consultar/",
                    payload,
                    format="json",
                )
                self.assertEqual(r.status_code, 400)
                self.assertIn("libros_ids", r.data)
