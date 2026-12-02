"""Endpoints REST internos de Inventario para Circulación y Catálogo."""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from inventario.internal_permissions import IsInventarioInternalService
from inventario.presentation.internal_serializers import (
    ConsultarExistenciasInternoSerializer,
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
