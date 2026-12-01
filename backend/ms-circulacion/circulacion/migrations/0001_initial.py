import django.db.models.deletion
from django.db import migrations, models

class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name="Prestamo", fields=[("prestamo_id", models.AutoField(primary_key=True, serialize=False)), ("ejemplar_id", models.PositiveIntegerField(db_index=True)), ("usuario_id", models.PositiveIntegerField(db_index=True)), ("fecha_prestamo", models.DateField()), ("fecha_limite", models.DateField()), ("fecha_devolucion", models.DateField(blank=True, null=True))], options={"db_table": "circulacion_prestamos"}),
        migrations.CreateModel(name="Sancion", fields=[("sancion_id", models.AutoField(primary_key=True, serialize=False)), ("tipo", models.CharField(max_length=100)), ("monto", models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True)), ("fecha_pago", models.DateField(blank=True, null=True)), ("fecha_inicio_bloqueo", models.DateField(blank=True, null=True)), ("fecha_fin_bloqueo", models.DateField(blank=True, null=True)), ("prestamo", models.ForeignKey(db_column="prestamo_id", on_delete=django.db.models.deletion.CASCADE, related_name="sanciones", to="circulacion.prestamo"))], options={"db_table": "circulacion_sanciones"}),
    ]

