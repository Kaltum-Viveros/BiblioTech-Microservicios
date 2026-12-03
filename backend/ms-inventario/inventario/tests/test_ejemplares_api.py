"""Pruebas HTTP de administración de ejemplares con dependencias remotas simuladas."""

from unittest.mock import patch

from rest_framework import status
from rest_framework.test import APITestCase

from inventario.clients.catalogo_client import (
    CatalogoNoDisponible,
    LibroNoEncontradoError,
)
from inventario.clients.identidad_client import (
    IdentidadNoDisponible,
    RolRemoto,
    UsuarioRemoto,
)
from inventario.models import Ejemplar, EstadoEjemplar


def usuario_remoto(nombre_rol="bibliotecario"):
    return UsuarioRemoto(
        usuario_id=7,
        nombre="Persona de prueba",
        email="persona@bibliotech.local",
        rol=RolRemoto(rol_id=3, nombre=nombre_rol, limite_prestamos_activos=0),
    )


class EjemplaresAdministracionAPITests(APITestCase):
    def setUp(self):
        self.url_lista = "/api/ejemplares/"
        self.parche_auth = patch(
            "inventario.clients.identidad_client.IdentidadClient.validar_token"
        )
        self.validar_token = self.parche_auth.start()
        self.addCleanup(self.parche_auth.stop)
        self.validar_token.return_value = usuario_remoto("bibliotecario")

        self.parche_obtener_libro = patch(
            "inventario.clients.catalogo_client.CatalogoClient.obtener_libro"
        )
        self.obtener_libro = self.parche_obtener_libro.start()
        self.addCleanup(self.parche_obtener_libro.stop)
        self.libros_catalogo = {
            1: {
                "libro_id": 1,
                "titulo": "Arquitectura de software: fundamentos",
                "isbn": "9780000000019",
                "fecha_publicacion": "2011-01-10",
            },
            2: {
                "libro_id": 2,
                "titulo": "Bases de datos relacionales",
                "isbn": "9780000000026",
                "fecha_publicacion": "2012-02-10",
            },
        }
        self.obtener_libro.side_effect = self._mock_obtener_libro

        self.parche_resolver = patch(
            "inventario.clients.catalogo_client.CatalogoClient.resolver_libros"
        )
        self.resolver_libros = self.parche_resolver.start()
        self.addCleanup(self.parche_resolver.stop)
        self.resolver_libros.side_effect = self._mock_resolver_libros

        self.client.credentials(HTTP_AUTHORIZATION="Bearer token-bibliotecario")

    def _mock_obtener_libro(self, libro_id):
        if libro_id not in self.libros_catalogo:
            raise LibroNoEncontradoError(f"No existe libro {libro_id}")
        return self.libros_catalogo[libro_id]

    def _mock_resolver_libros(self, libros_ids):
        encontrados = {
            pk: self.libros_catalogo[pk]
            for pk in dict.fromkeys(libros_ids)
            if pk in self.libros_catalogo
        }
        faltantes = [
            pk for pk in dict.fromkeys(libros_ids) if pk not in self.libros_catalogo
        ]
        return {"libros": encontrados, "no_encontrados": faltantes}

    # --- 1. Seguridad y control de acceso ---

    def test_sin_token_devuelve_401_y_no_consulta_identidad(self):
        self.client.credentials()
        self.assertEqual(self.client.get(self.url_lista).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.post(self.url_lista, {}, format="json").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.get("/api/ejemplares/1/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.patch("/api/ejemplares/1/", {}, format="json").status_code, status.HTTP_401_UNAUTHORIZED)
        self.validar_token.assert_not_called()

    def test_token_invalido_o_revocado_devuelve_401(self):
        self.validar_token.return_value = None
        self.assertEqual(self.client.get(self.url_lista).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_clave_interna_no_sustituye_bearer_en_administracion(self):
        self.client.credentials(HTTP_X_INTERNAL_SERVICE_KEY="clave-interna-larga-123456")
        self.assertEqual(self.client.get(self.url_lista).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_estudiante_y_docente_rechazados_con_403(self):
        ej = Ejemplar.objects.create(libro_id=1, codigo_inventario="SEG-001")
        for rol in ("estudiante", "docente"):
            with self.subTest(rol=rol):
                self.validar_token.return_value = usuario_remoto(rol)
                self.assertEqual(self.client.get(self.url_lista).status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(
                    self.client.post(self.url_lista, {"libro_id": 1, "codigo_inventario": "X-1"}, format="json").status_code,
                    status.HTTP_403_FORBIDDEN,
                )
                self.assertEqual(self.client.get(f"/api/ejemplares/{ej.ejemplar_id}/").status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(
                    self.client.patch(f"/api/ejemplares/{ej.ejemplar_id}/", {"estado": "ACTIVO"}, format="json").status_code,
                    status.HTTP_403_FORBIDDEN,
                )

    def test_identidad_no_disponible_devuelve_503(self):
        self.validar_token.side_effect = IdentidadNoDisponible()
        self.assertEqual(self.client.get(self.url_lista).status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    # --- 2. Listado, filtros, paginación y consulta por lotes ---

    def test_listado_paginacion_y_consulta_por_lote_en_catalogo(self):
        for n in range(1, 5):
            Ejemplar.objects.create(libro_id=1, codigo_inventario=f"PAG-{n:02d}", estado="ACTIVO")
        Ejemplar.objects.create(libro_id=2, codigo_inventario="PAG-05", estado="MANTENIMIENTO")

        respuesta = self.client.get(f"{self.url_lista}?page=1&page_size=3")
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data["count"], 5)
        self.assertEqual(len(respuesta.data["results"]), 3)
        self.resolver_libros.assert_called_once()

        primero = respuesta.data["results"][0]
        self.assertEqual(set(primero), {"ejemplar_id", "libro_id", "libro", "codigo_inventario", "estado"})
        self.assertEqual(set(primero["libro"]), {"libro_id", "titulo", "isbn"})

    def test_filtros_por_libro_estado_y_codigo(self):
        Ejemplar.objects.create(libro_id=1, codigo_inventario="FIL-ACT-1", estado="ACTIVO")
        Ejemplar.objects.create(libro_id=1, codigo_inventario="FIL-MNT-1", estado="MANTENIMIENTO")
        Ejemplar.objects.create(libro_id=2, codigo_inventario="OTRO-1", estado="BAJA")

        r_libro = self.client.get(f"{self.url_lista}?libro_id=1")
        self.assertEqual(r_libro.status_code, 200)
        self.assertEqual(r_libro.data["count"], 2)

        r_estado = self.client.get(f"{self.url_lista}?estado=mantenimiento")
        self.assertEqual(r_estado.status_code, 200)
        self.assertEqual(r_estado.data["count"], 1)
        self.assertEqual(r_estado.data["results"][0]["codigo_inventario"], "FIL-MNT-1")

        r_codigo = self.client.get(f"{self.url_lista}?codigo_inventario=OTRO")
        self.assertEqual(r_codigo.status_code, 200)
        self.assertEqual(r_codigo.data["count"], 1)

    # --- 3. Detalle ---

    def test_consulta_ejemplar_existente_e_inexistente(self):
        ej = Ejemplar.objects.create(libro_id=1, codigo_inventario="DET-001", estado="ACTIVO")
        r_ok = self.client.get(f"/api/ejemplares/{ej.ejemplar_id}/")
        self.assertEqual(r_ok.status_code, status.HTTP_200_OK)
        self.assertEqual(r_ok.data["codigo_inventario"], "DET-001")
        self.assertEqual(r_ok.data["libro"]["titulo"], self.libros_catalogo[1]["titulo"])

        r_404 = self.client.get("/api/ejemplares/99999/")
        self.assertEqual(r_404.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(r_404.data, {"detail": "Ejemplar no encontrado."})

    # --- 4. Registro ---

    def test_registro_valido_y_estado_por_defecto_activo(self):
        r = self.client.post(
            self.url_lista,
            {"libro_id": 1, "codigo_inventario": "REG-001"},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED)
        self.assertEqual(r.data["estado"], EstadoEjemplar.ACTIVO)
        self.assertEqual(r.data["libro"]["isbn"], "9780000000019")

    def test_registro_rechaza_libro_inexistente_duplicado_estado_y_campos_invalidos(self):
        Ejemplar.objects.create(libro_id=1, codigo_inventario="EXIST-01")

        casos = [
            ({"libro_id": 99999, "codigo_inventario": "NO-LIB"}, "libro_id"),
            ({"libro_id": 1, "codigo_inventario": "EXIST-01"}, "codigo_inventario"),
            ({"libro_id": 1, "codigo_inventario": "   "}, "codigo_inventario"),
            ({"libro_id": 1, "codigo_inventario": "A" * 16}, "codigo_inventario"),
            ({"libro_id": 1, "codigo_inventario": "EST-BAD", "estado": "PRESTADO"}, "estado"),
            ({"libro_id": 1, "codigo_inventario": "EXT-01", "ubicacion": "Pasillo 1"}, "ubicacion"),
        ]
        for payload, campo in casos:
            with self.subTest(payload=payload):
                r = self.client.post(self.url_lista, payload, format="json")
                self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn(campo, r.data)

        self.assertEqual(Ejemplar.objects.count(), 1)

    def test_registro_con_catalogo_no_disponible_devuelve_503_sin_crear(self):
        self.obtener_libro.side_effect = CatalogoNoDisponible()
        r = self.client.post(
            self.url_lista,
            {"libro_id": 1, "codigo_inventario": "CAT-503"},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(Ejemplar.objects.count(), 0)

    # --- 5. PATCH y operaciones bloqueadas por Circulación ---

    def test_patch_reactivacion_a_activo_y_mismo_estado_permitidos(self):
        for estado_inicial in ("MANTENIMIENTO", "BAJA"):
            with self.subTest(estado_inicial=estado_inicial):
                ej = Ejemplar.objects.create(
                    libro_id=1,
                    codigo_inventario=f"API-{estado_inicial[:3]}",
                    estado=estado_inicial,
                )
                r_mismo = self.client.patch(
                    f"/api/ejemplares/{ej.ejemplar_id}/",
                    {"estado": estado_inicial},
                    format="json",
                )
                self.assertEqual(r_mismo.status_code, status.HTTP_200_OK)
                self.assertEqual(r_mismo.data["estado"], estado_inicial)

                r_act = self.client.patch(
                    f"/api/ejemplares/{ej.ejemplar_id}/",
                    {"estado": "ACTIVO"},
                    format="json",
                )
                self.assertEqual(r_act.status_code, status.HTTP_200_OK)
                self.assertEqual(r_act.data["estado"], "ACTIVO")

        ej_act = Ejemplar.objects.create(libro_id=1, codigo_inventario="API-ACT", estado="ACTIVO")
        r_act_mismo = self.client.patch(
            f"/api/ejemplares/{ej_act.ejemplar_id}/",
            {"estado": "ACTIVO"},
            format="json",
        )
        self.assertEqual(r_act_mismo.status_code, status.HTTP_200_OK)
        self.assertEqual(r_act_mismo.data["estado"], "ACTIVO")

    def test_patch_mantenimiento_o_baja_permitido_sin_prestamo_activo(self):
        ej = Ejemplar.objects.create(libro_id=1, codigo_inventario="OK-HTTP", estado="ACTIVO")
        for estado in ("MANTENIMIENTO", "BAJA"):
            with self.subTest(estado=estado):
                with patch(
                    "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos",
                    return_value={ej.ejemplar_id: False},
                ):
                    r = self.client.patch(
                        f"/api/ejemplares/{ej.ejemplar_id}/",
                        {"estado": estado},
                        format="json",
                    )
                self.assertEqual(r.status_code, status.HTTP_200_OK)
                self.assertEqual(r.data["estado"], estado)
                ej.refresh_from_db()
                self.assertEqual(ej.estado, estado)

    def test_patch_mantenimiento_o_baja_rechazado_400_con_prestamo_activo(self):
        ej = Ejemplar.objects.create(libro_id=1, codigo_inventario="PREST-HTTP", estado="ACTIVO")
        for estado in ("MANTENIMIENTO", "BAJA"):
            with self.subTest(estado=estado):
                with patch(
                    "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos",
                    return_value={ej.ejemplar_id: True},
                ):
                    r = self.client.patch(
                        f"/api/ejemplares/{ej.ejemplar_id}/",
                        {"estado": estado},
                        format="json",
                    )
                self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("estado", r.data)
                self.assertIn("RN-04", str(r.data["estado"][0]))
                ej.refresh_from_db()
                self.assertEqual(ej.estado, "ACTIVO")

    def test_patch_mantenimiento_o_baja_rechazado_503_si_circulacion_no_disponible(self):
        from inventario.clients.circulacion_client import CirculacionNoDisponible

        ej = Ejemplar.objects.create(libro_id=1, codigo_inventario="BLQ-HTTP", estado="ACTIVO")
        for estado in ("MANTENIMIENTO", "BAJA"):
            with self.subTest(estado=estado):
                with patch(
                    "inventario.clients.circulacion_client.CirculacionClient.consultar_prestamos_activos",
                    side_effect=CirculacionNoDisponible(),
                ):
                    r = self.client.patch(
                        f"/api/ejemplares/{ej.ejemplar_id}/",
                        {"estado": estado},
                        format="json",
                    )
                self.assertEqual(r.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
                ej.refresh_from_db()
                self.assertEqual(ej.estado, "ACTIVO")

    def test_patch_rechaza_campos_no_autorizados_y_delete_devuelve_405(self):
        ej = Ejemplar.objects.create(libro_id=1, codigo_inventario="NO-MOD")
        for payload in (
            {"codigo_inventario": "OTRO"},
            {"libro_id": 2},
            {"estado": "ACTIVO", "disponible": True},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(
                    self.client.patch(f"/api/ejemplares/{ej.ejemplar_id}/", payload, format="json").status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

        self.assertEqual(
            self.client.delete(f"/api/ejemplares/{ej.ejemplar_id}/").status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
