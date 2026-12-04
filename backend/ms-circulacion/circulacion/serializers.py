from collections.abc import Mapping

from rest_framework import serializers


class PrestamoRegistroSerializer(serializers.Serializer):
    usuario_id = serializers.IntegerField(min_value=1, max_value=2147483647)
    ejemplar_id = serializers.IntegerField(min_value=1, max_value=2147483647)

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            errores = {
                campo: ["Campo no permitido."] for campo in sorted(set(data) - set(self.fields))
            }
            if errores:
                raise serializers.ValidationError(errores)
        return super().to_internal_value(data)


class PrestamoSerializer(serializers.Serializer):
    prestamo_id = serializers.IntegerField()
    usuario_id = serializers.IntegerField()
    ejemplar_id = serializers.IntegerField()
    fecha_prestamo = serializers.DateField()
    fecha_limite = serializers.DateField()
    fecha_devolucion = serializers.DateField(allow_null=True)

