from rest_framework import serializers


class PrestamoRegistroSerializer(serializers.Serializer):
    usuario_id = serializers.IntegerField(min_value=1)
    ejemplar_id = serializers.IntegerField(min_value=1)


class PrestamoSerializer(serializers.Serializer):
    prestamo_id = serializers.IntegerField()
    usuario_id = serializers.IntegerField()
    ejemplar_id = serializers.IntegerField()
    fecha_prestamo = serializers.DateField()
    fecha_limite = serializers.DateField()
    fecha_devolucion = serializers.DateField(allow_null=True)

