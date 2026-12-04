"""Endpoints REST internos de Inventario para Circulación y Catálogo."""

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from inventario.clients.catalogo_client import CatalogoClient, CatalogoNoDisponible, LibroNoEncontradoError
from inventario.repositories.ejemplar_repository import DjangoEjemplarRepository
from inventario.models import Ejemplar
from inventario.internal_permissions import IsInventarioInternalService
from inventario.presentation.internal_serializers import (
    ConsultarExistenciasInternoSerializer,
    ResolverEjemplaresInternoSerializer,
)
from inventario.services.disponibilidad_service import DisponibilidadService
from inventario.services.ejemplar_service import EjemplarNoEncontradoError


class InternalInventarioAPIView(APIView):
    authentication_classes = []
    permission_classes = [IsInventarioInternalService]


class EjemplarInternoView(InternalInventarioAPIView):
    def get(self, request, ejemplar_id):
        try:
            resultado = DisponibilidadService().consultar_disponibilidad_ejemplar(ejemplar_id)
        except EjemplarNoEncontradoError:
            return Response(
                {"detail": "Ejemplar no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(resultado, status=status.HTTP_200_OK)


class ConsultarExistenciasInternoView(InternalInventarioAPIView):
    def post(self, request):
        serializer = ConsultarExistenciasInternoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        existencias = DisponibilidadService().consultar_existencias_libros(
            serializer.validated_data["libros_ids"]
        )
        return Response({"existencias": existencias}, status=status.HTTP_200_OK)


class FichaEjemplarInternaView(InternalInventarioAPIView):
    def get(self, request, ejemplar_id):
        # La lectura bloqueante espera cualquier cambio de estado en curso.
        with transaction.atomic():
            ejemplar = DjangoEjemplarRepository().obtener_por_id(
                ejemplar_id, con_bloqueo=request.query_params.get("bloquear") == "1",
            )
            if ejemplar is None:
                return Response({"detail": "Ejemplar no encontrado."}, status=404)

        try:
            libro = CatalogoClient().obtener_libro(ejemplar.libro_id)
        except LibroNoEncontradoError as error:
            raise CatalogoNoDisponible() from error
        return Response({
            "ejemplar_id": ejemplar.ejemplar_id,
            "libro_id": ejemplar.libro_id,
            "libro": {campo: libro[campo] for campo in ("libro_id", "titulo", "isbn")},
            "codigo_inventario": ejemplar.codigo_inventario,
            "estado": ejemplar.estado,
        })


class ResolverEjemplaresInternoView(InternalInventarioAPIView):
    def post(self, request):
        serializer = ResolverEjemplaresInternoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = list(dict.fromkeys(serializer.validated_data["ejemplares_ids"]))
        encontrados = {
            fila["ejemplar_id"]: fila
            for fila in Ejemplar.objects.filter(pk__in=ids).values(
                "ejemplar_id", "libro_id", "codigo_inventario", "estado",
            )
        }
        return Response({
            "ejemplares": [encontrados[pk] for pk in ids if pk in encontrados],
            "no_encontrados": [pk for pk in ids if pk not in encontrados],
        })
