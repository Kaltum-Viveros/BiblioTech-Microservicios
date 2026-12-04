from django.utils import timezone
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from circulacion.clients import ServicioRemotoNoDisponible
from circulacion.serializers import PrestamoRegistroSerializer, PrestamoSerializer, PrestamosAdminConsultaSerializer
from circulacion.services.historial import consultar_historial
from circulacion.services import RecursoNoDisponible, registrar_prestamo, registrar_devolucion, registrar_pago, sanciones_personales
from django.db import DatabaseError, transaction
from circulacion.models import ControlEjemplar, Prestamo
from circulacion.services.prestamos import ErrorPrestamo, evaluar_elegibilidad
from circulacion.internal_permissions import IsCirculacionInternalService
from rest_framework import serializers

from rest_framework.permissions import IsAuthenticated

from circulacion.clients import buscar_lectores
from circulacion.permissions import IsBibliotecario


class PrestamoBaseView(APIView):
    permission_classes = [IsAuthenticated, IsBibliotecario]

    def handle_exception(self, error):
        if isinstance(error, ServicioRemotoNoDisponible):
            return Response({"detail": "Dependencia no disponible."}, status=503, exception=True)
        if isinstance(error, ErrorPrestamo):
            return Response({"codigo": error.codigo, "detail": str(error)}, status=error.estado, exception=True)
        return super().handle_exception(error)


class ElegibilidadView(PrestamoBaseView):
    def get(self, request):
        datos = PrestamoRegistroSerializer(data=dict(request.query_params.items()))
        datos.is_valid(raise_exception=True)
        return Response(evaluar_elegibilidad(**datos.validated_data))


class PrestamosAdminPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 50


class PrestamosView(PrestamoBaseView):
    def get(self, request):
        parametros = PrestamosAdminConsultaSerializer(data=dict(request.query_params.items()))
        parametros.is_valid(raise_exception=True)
        datos = parametros.validated_data
        paginador = PrestamosAdminPagination()
        resultados, resumen = consultar_historial(
            datos["estado"], datos["q"], timezone.localdate(),
            lambda prestamos: paginador.paginate_queryset(prestamos, request, view=self),
        )
        respuesta = paginador.get_paginated_response(resultados)
        respuesta.data["resumen"] = resumen
        return respuesta

    def post(self, request):
        datos = PrestamoRegistroSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        prestamo, usuario, ejemplar = registrar_prestamo(**datos.validated_data)
        return Response({
            **PrestamoSerializer(prestamo).data,
            "usuario": usuario,
            "ejemplar": ejemplar,
        }, status=201)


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

class BusquedaLectoresSerializer(serializers.Serializer):
    q = serializers.CharField(
        max_length=100,
        min_length=1,
        allow_blank=False,
        trim_whitespace=True,
    )

    limite = serializers.IntegerField(
        min_value=1,
        max_value=20,
        default=10,
    )

class BusquedaLectoresView(APIView):
    permission_classes = [
        IsAuthenticated,
        IsBibliotecario,
    ]

    def get(self, request):
        serializer = BusquedaLectoresSerializer(
            data=request.query_params,
        )
        serializer.is_valid(raise_exception=True)

        try:
            resultado = buscar_lectores(
                termino=serializer.validated_data["q"],
                limite=serializer.validated_data["limite"],
            )
        except ServicioRemotoNoDisponible:
            return Response(
                {
                    "detail": (
                        "La búsqueda de lectores no está "
                        "disponible temporalmente."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(resultado)

class VerificarCambioEstadoView(PrestamosActivosInternoView):
    def post(self, request):
        ids = serializers.ListField(
            child=serializers.IntegerField(min_value=1), min_length=1, max_length=1,
        ).run_validation(request.data.get("ejemplares_ids"))
        try:
            with transaction.atomic():
                # El registro puede estar esperando el bloqueo de Inventario.
                list(ControlEjemplar.objects.select_for_update(nowait=True).filter(pk=ids[0]))
                return super().post(request)
        except DatabaseError as error:
            causa = error.__cause__
            if causa is None or causa.args[0] != 3572:  # MySQL ER_LOCK_NOWAIT
                raise
            return Response({"detail": "Registro de préstamo en curso."}, status=503)
