from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from circulacion.clients import ServicioRemotoNoDisponible
from circulacion.serializers import PrestamoRegistroSerializer, PrestamoSerializer
from circulacion.services import RecursoNoDisponible, registrar_prestamo, registrar_devolucion, registrar_pago, sanciones_personales
from circulacion.models import Prestamo
from circulacion.internal_permissions import IsCirculacionInternalService
from rest_framework import serializers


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


class SancionPagoView(APIView):
    def post(self, request, sancion_id):
        try: sancion = registrar_pago(sancion_id)
        except RecursoNoDisponible as error: return Response({"detail": str(error)}, status=409)
        return Response({"sancion_id": sancion.sancion_id, "fecha_pago": sancion.fecha_pago})


class MisSancionesView(APIView):
    def get(self, request, usuario_id):
        datos = [{"sancion_id": s.sancion_id, "tipo": s.tipo, "monto": s.monto, "fecha_pago": s.fecha_pago} for s in sanciones_personales(usuario_id)]
        return Response(datos)

class PrestamosActivosInternoView(APIView):
    authentication_classes = []
    permission_classes = [IsCirculacionInternalService]
    def post(self, request):
        ids = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=100).run_validation(request.data.get("ejemplares_ids"))
        activos = set(Prestamo.objects.filter(ejemplar_id__in=ids, fecha_devolucion__isnull=True).values_list("ejemplar_id", flat=True))
        return Response({"prestamos_activos": [{"ejemplar_id": pk, "tiene_prestamo_activo": pk in activos} for pk in dict.fromkeys(ids)]})

