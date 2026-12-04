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
