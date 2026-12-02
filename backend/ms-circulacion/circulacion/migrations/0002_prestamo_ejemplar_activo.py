from django.db import migrations, models
def marcar_activos(apps, schema_editor):
    Prestamo=apps.get_model("circulacion", "Prestamo")
    for prestamo in Prestamo.objects.filter(fecha_devolucion__isnull=True):
        prestamo.ejemplar_activo_id=prestamo.ejemplar_id
        prestamo.save(update_fields=["ejemplar_activo_id"])
class Migration(migrations.Migration):
    dependencies=[("circulacion", "0001_initial")]
    operations=[migrations.AddField(model_name="prestamo", name="ejemplar_activo_id", field=models.PositiveIntegerField(null=True, unique=True)), migrations.RunPython(marcar_activos, migrations.RunPython.noop)]
