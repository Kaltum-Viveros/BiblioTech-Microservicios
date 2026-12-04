from django.utils import timezone
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from circulacion.clients import ServicioRemotoNoDisponible
from circulacion.serializers import PrestamoRegistroSerializer, PrestamoSerializer, PrestamosAdminConsultaSerializer
from circulacion.services.historial import consultar_historial
from circulacion.services.devoluciones import (
    buscar_activos, consultar_devolucion, consultar_estado_ejemplar, registrar_devolucion,
)
from circulacion.serializers import BusquedaDevolucionesSerializer, DevolucionSolicitudSerializer
from circulacion.services import registrar_prestamo, sanciones_personales
from django.db import DatabaseError, transaction
from circulacion.models import ControlEjemplar, Prestamo
from circulacion.services.prestamos import ErrorPrestamo, evaluar_elegibilidad
from circulacion.internal_permissions import IsCirculacionInternalService
from rest_framework import serializers

from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied

from circulacion.serializers import PagoSancionSerializer, SancionesConsultaSerializer
from circulacion.services.sanciones import (
    listar_administrativas, obtener_sancion, referencias_sanciones, registrar_pago, representar_sancion,
)

from circulacion.clients import buscar_lectores
from circulacion.permissions import IsBibliotecario, IsEstudianteODocente
from circulacion.serializers import MisPrestamosConsultaSerializer, MisSancionesConsultaSerializer
from circulacion.services.personales import consultar_mis_prestamos, consultar_mis_sanciones


class CirculacionView(APIView):
    def handle_exception(self, error):
        if isinstance(error, ServicioRemotoNoDisponible):
            return Response({"detail": "Dependencia no disponible."}, status=503, exception=True)
        if isinstance(error, ErrorPrestamo):
            return Response({"codigo": error.codigo, "detail": str(error)}, status=error.estado, exception=True)
        return super().handle_exception(error)


class PrestamoBaseView(CirculacionView):
    permission_classes = [IsAuthenticated, IsBibliotecario]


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


class DevolucionView(PrestamoBaseView):
    def get(self, request, prestamo_id):
        return Response(consultar_devolucion(prestamo_id))

    def post(self, request, prestamo_id):
        solicitud = DevolucionSolicitudSerializer(data=request.data)
        solicitud.is_valid(raise_exception=True)
        resultado, ejemplar_id = registrar_devolucion(prestamo_id)
        # La devolución ya está confirmada. El estado es una lectura de presentación.
        try:
            resultado["ejemplar_estado"] = consultar_estado_ejemplar(ejemplar_id)
        except ServicioRemotoNoDisponible:
            return Response({
                **resultado,
                "codigo": "DEVOLUCION_REGISTRADA_ESTADO_NO_DISPONIBLE",
                "detail": "La devolución se registró. El estado del ejemplar no está disponible.",
            }, status=503)
        return Response(resultado)


class DevolucionesPagination(PrestamosAdminPagination):
    max_page_size = 100


class PrestamosActivosDevolucionView(PrestamoBaseView):
    def get(self, request):
        parametros = BusquedaDevolucionesSerializer(data=dict(request.query_params.items()))
        parametros.is_valid(raise_exception=True)
        paginador = DevolucionesPagination()
        resultados = buscar_activos(
            parametros.validated_data["q"],
            lambda prestamos: paginador.paginate_queryset(prestamos, request, view=self),
        )
        return paginador.get_paginated_response(resultados)


class SancionesListView(PrestamoBaseView):
    def get(self, request):
        parametros = SancionesConsultaSerializer(data=dict(request.query_params.items()))
        parametros.is_valid(raise_exception=True)
        datos = parametros.validated_data
        paginador = PrestamosAdminPagination()
        resultados, resumen = listar_administrativas(
            termino=datos["q"], tipo=datos["tipo"], estado=datos["estado"],
            paginar=lambda sanciones: paginador.paginate_queryset(sanciones, request, view=self),
        )
        respuesta = paginador.get_paginated_response(resultados)
        respuesta.data["resumen"] = resumen
        return respuesta


class SancionDetailView(PrestamoBaseView):
    def get(self, request, sancion_id):
        sancion = obtener_sancion(sancion_id)
        return Response(representar_sancion(sancion, timezone.localdate(), referencias_sanciones([sancion])))


class SancionPagoView(PrestamoBaseView):
    def post(self, request, sancion_id):
        solicitud = PagoSancionSerializer(data=request.data)
        solicitud.is_valid(raise_exception=True)
        return Response(registrar_pago(sancion_id))


class ConsultaPersonalView(CirculacionView):
    permission_classes = [IsAuthenticated, IsEstudianteODocente]


class MisPrestamosPagination(PrestamosAdminPagination):
    page_size = 8
    max_page_size = 20


class MisPrestamosView(ConsultaPersonalView):
    def get(self, request):
        parametros = MisPrestamosConsultaSerializer(data=dict(request.query_params.items()))
        parametros.is_valid(raise_exception=True)
        paginador = MisPrestamosPagination()
        resultados, resumen, cuenta = consultar_mis_prestamos(
            request.user.usuario_id, request.user.rol.limite_prestamos_activos,
            parametros.validated_data["filtro"], timezone.localdate(),
            lambda prestamos: paginador.paginate_queryset(prestamos, request, view=self),
        )
        respuesta = paginador.get_paginated_response(resultados)
        respuesta.data.update(resumen=resumen, estado_cuenta=cuenta)
        return respuesta


class MisSancionesPersonalesView(ConsultaPersonalView):
    def get(self, request):
        parametros = MisSancionesConsultaSerializer(data=dict(request.query_params.items()))
        parametros.is_valid(raise_exception=True)
        datos = parametros.validated_data
        paginador = PrestamosAdminPagination()
        resultados, resumen = consultar_mis_sanciones(
            request.user.usuario_id, datos["tipo"], datos["estado"], timezone.localdate(),
            lambda sanciones: paginador.paginate_queryset(sanciones, request, view=self),
        )
        respuesta = paginador.get_paginated_response(resultados)
        respuesta.data["resumen"] = resumen
        return respuesta


class MisSancionesView(APIView):
    def get(self, request, usuario_id):
        if request.user.usuario_id != usuario_id and not IsBibliotecario().has_permission(request, self):
            raise PermissionDenied()
        datos = [{"sancion_id": s.sancion_id, "tipo": s.tipo, "monto": s.monto, "fecha_pago": s.fecha_pago} for s in sanciones_personales(usuario_id)]
        return Response(datos)

class PrestamosActivosInternoView(APIView):
    authentication_classes = []
    permission_classes = [IsCirculacionInternalService]
    def post(self, request):
        ids = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=100).run_validation(request.data.get("ejemplares_ids"))
        activos = set(Prestamo.objects.filter(ejemplar_id__in=ids, fecha_devolucion__isnull=True).values_list("ejemplar_id", flat=True))
        return Response({"prestamos_activos": [{"ejemplar_id": pk, "tiene_prestamo_activo": pk in activos} for pk in dict.fromkeys(ids)]})

class PrestamosActivosUsuarioInternoView(APIView):
    """Verifica prestamos vigentes por lector para el cambio de rol en Identidad."""

    authentication_classes = []
    permission_classes = [IsCirculacionInternalService]

    def get(self, request):
        parametros = PrestamosActivosUsuarioConsultaSerializer(data=request.query_params)
        parametros.is_valid(raise_exception=True)
        existe = Prestamo.objects.filter(
            usuario_id=parametros.validated_data["usuario_id"],
            fecha_devolucion__isnull=True,
        ).exists()
        return Response({"tiene_prestamos_activos": existe})


class PrestamosActivosUsuarioConsultaSerializer(serializers.Serializer):
    usuario_id = serializers.IntegerField(min_value=1)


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
