from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from circulacion.clients import ServicioRemotoNoDisponible
from circulacion.serializers import PrestamoRegistroSerializer, PrestamoSerializer
from circulacion.services import RecursoNoDisponible, registrar_prestamo, registrar_devolucion


class PrestamosView(APIView):
    def post(self, request):
        datos = PrestamoRegistroSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        try:
            prestamo = registrar_prestamo(**datos.validated_data)
        except ServicioRemotoNoDisponible:
            return Response({"detail": "Dependencia no disponible."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except RecursoNoDisponible as error:
            return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
        return Response(PrestamoSerializer(prestamo).data, status=status.HTTP_201_CREATED)


class DevolucionView(APIView):
    def post(self, request, prestamo_id):
        try:
            prestamo = registrar_devolucion(prestamo_id)
        except RecursoNoDisponible as error:
            return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
        return Response(PrestamoSerializer(prestamo).data)

