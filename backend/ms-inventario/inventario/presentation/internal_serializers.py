"""Serializadores para la API interna REST de Inventario."""

from rest_framework import serializers


class ConsultarExistenciasInternoSerializer(serializers.Serializer):
    libros_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=True,
        allow_empty=False,
        max_length=100,
    )

    def to_internal_value(self, data):
        if isinstance(data, dict) and isinstance(data.get("libros_ids"), list):
            for valor in data["libros_ids"]:
                if isinstance(valor, bool):
                    raise serializers.ValidationError(
                        {"libros_ids": ["Todos los identificadores deben ser enteros positivos."]}
                    )
        return super().to_internal_value(data)


class ResolverEjemplaresInternoSerializer(serializers.Serializer):
    ejemplares_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=2147483647),
        allow_empty=False,
        max_length=100,
    )
