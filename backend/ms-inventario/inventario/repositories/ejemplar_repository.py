"""Acceso a datos local para ejemplares físicos en db_inventario."""

from abc import ABC, abstractmethod
from typing import Dict, Iterable, Optional

from django.db import transaction
from django.db.models import QuerySet

from inventario.models import Ejemplar


class IEjemplarRepository(ABC):
    """Contrato de persistencia de ejemplares dentro de Inventario."""

    @abstractmethod
    def listar(self, filtros: Optional[Dict] = None) -> QuerySet[Ejemplar]:
        pass

    @abstractmethod
    def obtener_por_id(self, ejemplar_id: int, con_bloqueo: bool = False) -> Optional[Ejemplar]:
        pass

    @abstractmethod
    def obtener_por_codigo(self, codigo_inventario: str) -> Optional[Ejemplar]:
        pass

    @abstractmethod
    def crear(self, ejemplar: Ejemplar) -> Ejemplar:
        pass

    @abstractmethod
    def actualizar(self, ejemplar: Ejemplar, campos: Optional[Iterable[str]] = None) -> Ejemplar:
        pass


class DjangoEjemplarRepository(IEjemplarRepository):
    """Implementación Django ORM sin referencias ORM a Catálogo ni Circulación."""

    def listar(self, filtros: Optional[Dict] = None) -> QuerySet[Ejemplar]:
        queryset = Ejemplar.objects.order_by("ejemplar_id")
        if not filtros:
            return queryset

        if filtros.get("libro_id"):
            queryset = queryset.filter(libro_id=filtros["libro_id"])

        if filtros.get("estado"):
            queryset = queryset.filter(estado=filtros["estado"])

        if filtros.get("codigo_inventario"):
            queryset = queryset.filter(
                codigo_inventario__icontains=filtros["codigo_inventario"].strip()
            )

        return queryset

    def obtener_por_id(self, ejemplar_id: int, con_bloqueo: bool = False) -> Optional[Ejemplar]:
        queryset = Ejemplar.objects
        if con_bloqueo:
            queryset = queryset.select_for_update()
        return queryset.filter(ejemplar_id=ejemplar_id).first()

    def obtener_por_codigo(self, codigo_inventario: str) -> Optional[Ejemplar]:
        return (
            Ejemplar.objects
            .filter(codigo_inventario__iexact=codigo_inventario.strip())
            .first()
        )

    def crear(self, ejemplar: Ejemplar) -> Ejemplar:
        with transaction.atomic():
            ejemplar.save(force_insert=True)
        return ejemplar

    def actualizar(self, ejemplar: Ejemplar, campos: Optional[Iterable[str]] = None) -> Ejemplar:
        with transaction.atomic():
            if campos:
                ejemplar.save(update_fields=list(campos))
            else:
                ejemplar.save()
        return ejemplar
