"""Serializadores de administración de ejemplares físicos."""

from rest_framework import serializers

from inventario.models import Ejemplar, EstadoEjemplar
from inventario.presentation.common_serializers import CamposPermitidosSerializer


class EjemplarSerializer(serializers.ModelSerializer):
    """Representación pública administrativa compatible con el contrato original."""

    libro = serializers.SerializerMethodField()

    class Meta:
        model = Ejemplar
        fields = [
            "ejemplar_id",
            "libro_id",
            "libro",
            "codigo_inventario",
            "estado",
        ]

    def get_libro(self, ejemplar):
        libros = self.context.get("libros") or {}
        info = libros.get(ejemplar.libro_id)
        if info is None:
            return None
        return {
            "libro_id": info["libro_id"],
            "titulo": info["titulo"],
            "isbn": info["isbn"],
        }


class EjemplarRegistroSerializer(CamposPermitidosSerializer):
    libro_id = serializers.IntegerField(min_value=1, required=True)
    codigo_inventario = serializers.CharField(
        max_length=15,
        required=True,
        allow_blank=False,
        trim_whitespace=False,
    )
    estado = serializers.CharField(
        max_length=15,
        required=False,
        default=EstadoEjemplar.ACTIVO,
    )

    def validate_codigo_inventario(self, value):
        limpio = value.strip()
        if not limpio:
            raise serializers.ValidationError(
                "El código de inventario no puede estar vacío."
            )
        if len(limpio) > 15:
            raise serializers.ValidationError(
                "El código de inventario no puede exceder los 15 caracteres."
            )
        return limpio

    def validate_estado(self, value):
        if not value:
            return EstadoEjemplar.ACTIVO
        normalizado = value.strip().upper()
        if normalizado not in EstadoEjemplar.values:
            raise serializers.ValidationError(
                f"Estado no válido (RN-03). Opciones permitidas: {list(EstadoEjemplar.values)}"
            )
        return normalizado


class EjemplarCambioEstadoSerializer(CamposPermitidosSerializer):
    estado = serializers.CharField(
        max_length=15,
        required=True,
        allow_blank=False,
    )

    def validate_estado(self, value):
        limpio = value.strip().upper()
        if limpio not in EstadoEjemplar.values:
            raise serializers.ValidationError(
                f"Estado no válido (RN-03). Opciones permitidas: {list(EstadoEjemplar.values)}"
            )
        return limpio
