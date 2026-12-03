"""Lógica de negocio para la administración de ejemplares físicos.

Reglas aplicadas en esta etapa:
- RN-02: Código de inventario único de máximo 15 caracteres.
- RN-03: Estados físicos permitidos (ACTIVO, MANTENIMIENTO, BAJA) y ACTIVO por defecto.
- Validación remota de libro_id contra Catálogo mediante REST interno.

Operaciones todavía bloqueadas hasta integrar el contrato correspondiente con Circulación:
- Eliminación física en servicio (requiere validar RN-20: sin historial de préstamos).

Nota de concurrencia distribuida:
- `cambiar_estado` valida préstamos activos vía `CirculacionClient` (fallo cerrado 503), pero la exclusión mutua entre `POST /api/prestamos/` en `ms-circulacion` y `PATCH /api/ejemplares/{id}/` en `ms-inventario` requiere además el protocolo de reserva/confirmación en Circulación.
"""

from typing import Dict, Optional, Tuple

from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from rest_framework.exceptions import APIException

from inventario.clients.catalogo_client import (
    CatalogoClient,
    LibroNoEncontradoError,
)
from inventario.clients.circulacion_client import CirculacionClient
from inventario.models import Ejemplar, EstadoEjemplar
from inventario.repositories.ejemplar_repository import (
    DjangoEjemplarRepository,
    IEjemplarRepository,
)


def _es_error_codigo_inventario(exc: IntegrityError) -> bool:
    """Detecta colisiones de unicidad en codigo_inventario sin enmascarar otros errores."""
    mensaje = " ".join(str(arg) for arg in exc.args).lower()
    return "codigo_inventario" in mensaje


class EjemplarNoEncontradoError(Exception):
    pass


class CodigoInventarioDuplicadoError(Exception):
    pass


class CodigoInventarioInvalidoError(Exception):
    pass


class EstadoEjemplarInvalidoError(Exception):
    pass


class EjemplarConPrestamoActivoError(Exception):
    pass


class OperacionDependienteCirculacionError(APIException):
    """Falla cerrada cuando la operación requiere consultar préstamos en Circulación."""

    status_code = 503
    default_detail = (
        "Operación no disponible temporalmente: requiere verificar préstamos en Circulación."
    )
    default_code = "circulacion_no_disponible"


class EjemplarService:
    def __init__(
        self,
        ejemplar_repository: Optional[IEjemplarRepository] = None,
        catalogo_client: Optional[CatalogoClient] = None,
        circulacion_client: Optional[CirculacionClient] = None,
    ):
        self.ejemplar_repository = (
            ejemplar_repository
            if ejemplar_repository is not None
            else DjangoEjemplarRepository()
        )
        self.catalogo_client = (
            catalogo_client if catalogo_client is not None else CatalogoClient()
        )
        self.circulacion_client = (
            circulacion_client
            if circulacion_client is not None
            else CirculacionClient()
        )

    def validar_codigo_inventario(
        self,
        codigo: Optional[str],
        ejemplar_id: Optional[int] = None,
    ) -> str:
        if not codigo or not isinstance(codigo, str):
            raise CodigoInventarioInvalidoError(
                "El código de inventario no puede estar vacío."
            )

        codigo_limpio = codigo.strip()
        if not codigo_limpio:
            raise CodigoInventarioInvalidoError(
                "El código de inventario no puede estar compuesto únicamente de espacios."
            )

        if len(codigo_limpio) > 15:
            raise CodigoInventarioInvalidoError(
                "El código de inventario no puede exceder los 15 caracteres."
            )

        existente = self.ejemplar_repository.obtener_por_codigo(codigo_limpio)
        if existente is not None and existente.ejemplar_id != ejemplar_id:
            raise CodigoInventarioDuplicadoError(
                f"El código de inventario '{codigo_limpio}' ya se encuentra registrado (RN-02)."
            )

        return codigo_limpio

    def validar_estado(self, estado: Optional[str]) -> str:
        if not estado or not isinstance(estado, str):
            raise EstadoEjemplarInvalidoError(
                "El estado del ejemplar no puede estar vacío."
            )

        estado_normalizado = estado.strip().upper()
        if estado_normalizado not in EstadoEjemplar.values:
            raise EstadoEjemplarInvalidoError(
                f"El estado '{estado}' no es válido (RN-03). "
                f"Debe ser uno de: {list(EstadoEjemplar.values)}."
            )

        return estado_normalizado

    def listar_ejemplares(self, filtros: Optional[Dict] = None) -> QuerySet[Ejemplar]:
        return self.ejemplar_repository.listar(filtros)

    def obtener_ejemplar(self, ejemplar_id: int) -> Ejemplar:
        ejemplar = self.ejemplar_repository.obtener_por_id(ejemplar_id)
        if ejemplar is None:
            raise EjemplarNoEncontradoError(f"No existe un ejemplar con ID {ejemplar_id}.")
        return ejemplar

    def registrar_ejemplar(self, datos: Dict) -> Tuple[Ejemplar, dict]:
        libro_id = datos.get("libro_id")
        if type(libro_id) is not int or libro_id <= 0:
            raise LibroNoEncontradoError(
                "Debe indicarse el identificador de un libro válido para registrar un ejemplar."
            )

        codigo_limpio = self.validar_codigo_inventario(datos.get("codigo_inventario"))

        estado_solicitado = datos.get("estado")
        if not estado_solicitado:
            estado_final = EstadoEjemplar.ACTIVO
        else:
            estado_final = self.validar_estado(estado_solicitado)

        # Validar existencia en Catálogo antes de persistir en Inventario.
        libro_info = self.catalogo_client.obtener_libro(libro_id)

        ejemplar = Ejemplar(
            libro_id=libro_id,
            codigo_inventario=codigo_limpio,
            estado=estado_final,
        )

        try:
            creado = self.ejemplar_repository.crear(ejemplar)
        except IntegrityError as exc:
            if _es_error_codigo_inventario(exc):
                raise CodigoInventarioDuplicadoError(
                    f"El código de inventario '{codigo_limpio}' ya está registrado."
                ) from exc
            raise

        return creado, libro_info

    def cambiar_estado(self, ejemplar_id: int, nuevo_estado: str) -> Ejemplar:
        estado_normalizado = self.validar_estado(nuevo_estado)

        with transaction.atomic():
            ejemplar = self.ejemplar_repository.obtener_por_id(
                ejemplar_id,
                con_bloqueo=True,
            )
            if ejemplar is None:
                raise EjemplarNoEncontradoError(
                    f"No existe un ejemplar con ID {ejemplar_id}."
                )

            if ejemplar.estado == estado_normalizado:
                return ejemplar

            if estado_normalizado in (
                EstadoEjemplar.MANTENIMIENTO,
                EstadoEjemplar.BAJA,
            ):
                prestamos_activos = self.circulacion_client.consultar_prestamos_activos(
                    [ejemplar_id]
                )
                if prestamos_activos.get(ejemplar_id):
                    raise EjemplarConPrestamoActivoError(
                        f"No se puede cambiar el estado a '{estado_normalizado}' "
                        f"porque el ejemplar '{ejemplar.codigo_inventario}' "
                        "tiene un préstamo activo en curso (RN-04)."
                    )

            ejemplar.estado = estado_normalizado
            self.ejemplar_repository.actualizar(ejemplar, campos=["estado"])

            return ejemplar

    def eliminar_ejemplar(self, ejemplar_id: int) -> None:
        raise OperacionDependienteCirculacionError(
            "La eliminación de ejemplares requiere consultar su historial de préstamos "
            "en Circulación (RN-20), contrato aún pendiente de integración."
        )
