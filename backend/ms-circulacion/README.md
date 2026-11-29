# Microservicio de Circulación

Circulación es propietario de préstamos y sanciones. Inventario es propietario
de los ejemplares; por eso `ejemplar_id` y `usuario_id` son referencias por ID
a Inventario e Identidad, sin llaves foráneas entre microservicios.

Con `ms-circulacion` activo, las migraciones se aplican al inicio. Para cargar
datos reproducibles de desarrollo:

```bash
docker compose exec -T ms-circulacion python manage.py seed_circulacion_demo
```

El comando es idempotente y crea un ejemplar activo para el libro `1`, un
préstamo vencido del usuario `1` y su multa económica correspondiente.
