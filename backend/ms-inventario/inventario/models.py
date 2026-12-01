"""Modelos propios del microservicio de Inventario.

No existen llaves foráneas ni acceso SQL directo hacia las bases de Catálogo,
Identidad o Circulación; la referencia a Libro se conserva por identificador
lógico (`libro_id`) y se validará mediante REST interno en la capa de servicios.

No incluye los modelos `Prestamo` ni `Sancion`, los cuales pertenecen al
microservicio independiente `ms-circulacion`.
"""

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class EstadoEjemplar(models.TextChoices):
    """Estados físicos operativos permitidos para un ejemplar (RN-03)."""

    ACTIVO = "ACTIVO", "Activo"
    MANTENIMIENTO = "MANTENIMIENTO", "Mantenimiento"
    BAJA = "BAJA", "Baja"


class Ejemplar(models.Model):
    """Copia física inventariada de un libro perteneciente al Catálogo."""

    ejemplar_id = models.AutoField(primary_key=True)

    # Referencia lógica a Libro.libro_id en ms-catalogo (sin ForeignKey externa).
    libro_id = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
    )

    codigo_inventario = models.CharField(
        max_length=15,
        unique=True,
    )

    estado = models.CharField(
        max_length=15,
        choices=EstadoEjemplar.choices,
        default=EstadoEjemplar.ACTIVO,
    )

    class Meta:
        indexes = [
            # El prefijo libro_id acelera listados por libro y futuros conteos por estado.
            models.Index(
                fields=["libro_id", "estado"],
                name="inv_ejemplar_libro_est_idx",
            ),
            models.Index(
                fields=["estado"],
                name="inv_ejemplar_estado_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(libro_id__gte=1),
                name="inv_ejemplar_libro_pos_ck",
            ),
            models.CheckConstraint(
                condition=~models.Q(codigo_inventario=""),
                name="inv_ejemplar_cod_no_vacio_ck",
            ),
            models.CheckConstraint(
                condition=models.Q(estado__in=EstadoEjemplar.values),
                name="inv_ejemplar_estado_ck",
            ),
        ]

    def clean(self):
        super().clean()
        if isinstance(self.codigo_inventario, str) and not self.codigo_inventario.strip():
            raise ValidationError(
                {
                    "codigo_inventario": (
                        "El código de inventario no puede estar vacío ni contener solo espacios."
                    )
                }
            )

    def __str__(self):
        return f"Ejemplar {self.codigo_inventario} ({self.estado})"
