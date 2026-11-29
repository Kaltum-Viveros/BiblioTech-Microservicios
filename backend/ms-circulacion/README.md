# Microservicio de Circulación

Circulación es propietario de préstamos y sanciones. Inventario es propietario
de los ejemplares; por eso `ejemplar_id` y `usuario_id` son referencias por ID
a Inventario e Identidad, sin llaves foráneas entre microservicios.

Con `ms-circulacion` activo, las migraciones se aplican al inicio. Para cargar
datos reproducibles de desarrollo:

```bash
docker compose exec -T ms-circulacion python manage.py seed_circulacion_demo
```

El comando es idempotente y crea un préstamo vencido que referencia el
ejemplar `1` y el usuario `1`, junto con su multa económica correspondiente.

## Verificación

```bash
docker compose exec -T ms-circulacion python manage.py test circulacion
curl http://localhost:8000/health/ready/
```

Las dependencias remotas se consultan exclusivamente con contratos HTTP
internos: Identidad resuelve usuarios e Inventario resuelve ejemplares y su
disponibilidad. Circulación no comparte tablas ni credenciales de base de datos.
