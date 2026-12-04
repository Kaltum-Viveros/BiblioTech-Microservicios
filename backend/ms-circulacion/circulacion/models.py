from django.db import models

class Prestamo(models.Model):
    prestamo_id = models.AutoField(primary_key=True)
    ejemplar_id = models.PositiveIntegerField(db_index=True)
    ejemplar_activo_id = models.PositiveIntegerField(null=True, unique=True)
    usuario_id = models.PositiveIntegerField(db_index=True)
    fecha_prestamo = models.DateField()
    fecha_limite = models.DateField()
    fecha_devolucion = models.DateField(null=True, blank=True)
    class Meta: db_table = "circulacion_prestamos"

class Sancion(models.Model):
    sancion_id = models.AutoField(primary_key=True)
    prestamo = models.ForeignKey(Prestamo, on_delete=models.CASCADE, db_column="prestamo_id", related_name="sanciones")
    tipo = models.CharField(max_length=100)
    monto = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    fecha_pago = models.DateField(null=True, blank=True)
    fecha_inicio_bloqueo = models.DateField(null=True, blank=True)
    fecha_fin_bloqueo = models.DateField(null=True, blank=True)
    class Meta: db_table = "circulacion_sanciones"



class ControlLector(models.Model):
    usuario_id = models.PositiveIntegerField(primary_key=True)


class ControlEjemplar(models.Model):
    ejemplar_id = models.PositiveIntegerField(primary_key=True)
