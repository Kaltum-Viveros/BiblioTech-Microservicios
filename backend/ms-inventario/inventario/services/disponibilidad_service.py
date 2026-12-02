"""Cálculo de disponibilidad real y existencias por libro en Inventario."""

from typing import Optional

from inventario.clients.circulacion_client import CirculacionClient
from inventario.models import Ejemplar, EstadoEjemplar
from inventario.repositories.ejemplar_repository import (
    DjangoEjemplarRepository,
    IEjemplarRepository,
)
from inventario.services.ejemplar_service import EjemplarNoEncontradoError


class DisponibilidadService:
    def __init__(
        self,
        ejemplar_repository: Optional[IEjemplarRepository] = None,
        circulacion_client: Optional[CirculacionClient] = None,
    ):
        self.ejemplar_repository = (
            ejemplar_repository
            if ejemplar_repository is not None
            else DjangoEjemplarRepository()
        )
        self.circulacion_client = (
            circulacion_client if circulacion_client is not None else CirculacionClient()
        )

    def consultar_disponibilidad_ejemplar(self, ejemplar_id: int) -> dict:
        """Retorna {ejemplar_id, estado, disponible} conforme a RN-03 y RN-05."""
        ejemplar = self.ejemplar_repository.obtener_por_id(ejemplar_id)
        if ejemplar is None:
            raise EjemplarNoEncontradoError(f"No existe un ejemplar con ID {ejemplar_id}.")

        if ejemplar.estado != EstadoEjemplar.ACTIVO:
            return {
                "ejemplar_id": ejemplar.ejemplar_id,
                "estado": ejemplar.estado,
                "disponible": False,
            }

        prestamos = self.circulacion_client.consultar_prestamos_activos([ejemplar.ejemplar_id])
        return {
            "ejemplar_id": ejemplar.ejemplar_id,
            "estado": ejemplar.estado,
            "disponible": not prestamos[ejemplar.ejemplar_id],
        }

    def consultar_existencias_libros(self, libros_ids: list[int]) -> list[dict]:
        """Calcula stock_total (excluye BAJA) y stock_disponible por lote de libros."""
        ids = list(dict.fromkeys(libros_ids))
        if not ids:
            return []

        stock_total = {pk: 0 for pk in ids}
        stock_disponible = {pk: 0 for pk in ids}

        filas = list(
            Ejemplar.objects
            .filter(libro_id__in=ids)
            .exclude(estado=EstadoEjemplar.BAJA)
            .values("ejemplar_id", "libro_id", "estado")
        )

        activos = []
        for fila in filas:
            libro_id = fila["libro_id"]
            stock_total[libro_id] += 1
            if fila["estado"] == EstadoEjemplar.ACTIVO:
                activos.append(fila)

        if activos:
            activos_ids = [fila["ejemplar_id"] for fila in activos]
            prestamos = self.circulacion_client.consultar_prestamos_activos(activos_ids)
            for fila in activos:
                if not prestamos[fila["ejemplar_id"]]:
                    stock_disponible[fila["libro_id"]] += 1

        return [
            {
                "libro_id": pk,
                "stock_total": stock_total[pk],
                "stock_disponible": stock_disponible[pk],
            }
            for pk in ids
        ]
