from collections.abc import Mapping

from rest_framework import serializers


class CamposPermitidosSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            errores = {
                campo: ["Campo no permitido."] for campo in sorted(set(data) - set(self.fields))
            }
            if errores:
                raise serializers.ValidationError(errores)
        return super().to_internal_value(data)


class PrestamoRegistroSerializer(CamposPermitidosSerializer):
    usuario_id = serializers.IntegerField(min_value=1, max_value=2147483647)
    ejemplar_id = serializers.IntegerField(min_value=1, max_value=2147483647)


class PrestamosAdminConsultaSerializer(CamposPermitidosSerializer):
    q = serializers.CharField(allow_blank=True, max_length=100, default="")
    estado = serializers.ChoiceField(
        choices=("todos", "en_prestamo", "vencidos", "devueltos"), default="todos",
    )
    page = serializers.IntegerField(min_value=1, required=False)
    page_size = serializers.IntegerField(min_value=1, max_value=50, required=False)


class PrestamoSerializer(serializers.Serializer):
    prestamo_id = serializers.IntegerField()
    usuario_id = serializers.IntegerField()
    ejemplar_id = serializers.IntegerField()
    fecha_prestamo = serializers.DateField()
    fecha_limite = serializers.DateField()
    fecha_devolucion = serializers.DateField(allow_null=True)




class DevolucionSolicitudSerializer(CamposPermitidosSerializer):
    pass


class BusquedaDevolucionesSerializer(CamposPermitidosSerializer):
    q = serializers.CharField(max_length=100)
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=10)



class SancionesConsultaSerializer(CamposPermitidosSerializer):
    q = serializers.CharField(allow_blank=True, max_length=100, default="")
    tipo = serializers.ChoiceField(choices=("todos", "ECONOMICA", "BLOQUEO"), default="todos")
    estado = serializers.ChoiceField(
        choices=("todos", "pendiente", "pagada", "vigente", "finalizada"), default="todos",
    )
    page = serializers.IntegerField(min_value=1, required=False)
    page_size = serializers.IntegerField(min_value=1, max_value=50, required=False)


class PagoSancionSerializer(CamposPermitidosSerializer):
    pass


class MisPrestamosConsultaSerializer(CamposPermitidosSerializer):
    filtro = serializers.ChoiceField(
        choices=("todos", "activos", "vencidos", "devueltos"), default="todos",
    )
    page = serializers.IntegerField(min_value=1, required=False)
    page_size = serializers.IntegerField(min_value=1, max_value=20, required=False)


class MisSancionesConsultaSerializer(CamposPermitidosSerializer):
    ESTADOS_MULTAS = ("pendientes", "pagadas")
    ESTADOS_BLOQUEOS = ("programados", "vigentes", "concluidos")

    tipo = serializers.ChoiceField(choices=("todas", "economicas", "bloqueos"), default="todas")
    estado = serializers.ChoiceField(
        choices=("todos", *ESTADOS_MULTAS, *ESTADOS_BLOQUEOS), default="todos",
    )
    page = serializers.IntegerField(min_value=1, required=False)
    page_size = serializers.IntegerField(min_value=1, max_value=50, required=False)

    def validate(self, attrs):
        tipo, estado = attrs["tipo"], attrs["estado"]
        if tipo == "economicas" and estado in self.ESTADOS_BLOQUEOS:
            raise serializers.ValidationError({"estado": "El estado solicitado no es aplicable a multas económicas."})
        if tipo == "bloqueos" and estado in self.ESTADOS_MULTAS:
            raise serializers.ValidationError({"estado": "El estado solicitado no es aplicable a bloqueos temporales."})
        return attrs
