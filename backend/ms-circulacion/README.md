# Microservicio de Circulación

Circulación es uno de los cuatro microservicios independientes de BiblioTech. Es propietario de préstamos, devoluciones, sanciones, multas, bloqueos y registros de control (`Prestamo`, `Sancion`, `ControlLector`, `ControlEjemplar`) en su propia base `db_circulacion`. No es propietario de `Ejemplar` (pertenece a `ms-inventario`) ni de `Usuario` (pertenece a `ms-identidad`).

- **Puerto local de depuración:** `http://127.0.0.1:18083`
- **Base interna Docker:** `http://ms-circulacion:8000`
- **Contratos internos:** [ms_circulacion_interna.md](../../Documentacion/API/ms_circulacion_interna.md)

## Modelos propios (`db_circulacion`)

- `Prestamo`: `prestamo_id`, `ejemplar_id`, `ejemplar_activo_id` (`UNIQUE` mientras `fecha_devolucion` es nula), `usuario_id`, `fecha_prestamo`, `fecha_limite`, `fecha_devolucion`.
- `Sancion`: `sancion_id`, `prestamo` (FK local), `tipo`, `monto`, `fecha_pago`, `fecha_inicio_bloqueo`, `fecha_fin_bloqueo`.
- `ControlLector` y `ControlEjemplar`: registros locales de bloqueo (`select_for_update`) para serializar operaciones por lector y ejemplar.

## Endpoints públicos e internos (`circulacion/urls.py`)

- **Públicos (vía Gateway `:8000`):** `/api/prestamos/`, `/api/prestamos/mios/`, `/api/prestamos/seleccion/usuarios/`, `/api/prestamos/elegibilidad/`, `/api/prestamos/{prestamo_id}/devolucion/`, `/api/devoluciones/prestamos-activos/`, `/api/sanciones/`, `/api/sanciones/mias/`, `/api/sanciones/{sancion_id}/`, `/api/sanciones/{sancion_id}/pago/`, y `/api/usuarios/{usuario_id}/sanciones/` (pendiente en Nginx).
- **Internos (`X-Internal-Service-Key`):** `POST /api/internal/prestamos/activos/consultar/` y `POST /api/internal/prestamos/verificar-cambio-estado/`.

## Dependencias remotas

- **`ms-identidad`:** validación de tokens Bearer (`CirculacionTokenAuthentication`), búsqueda de lectores y consulta de ficha de usuario.
- **`ms-inventario`:** consulta de ficha física (`?bloquear=1`), disponibilidad y resolución en lote de ejemplares.

## Datos de demostración y verificación

```bash
docker compose exec -T ms-circulacion python manage.py seed_circulacion_demo --usuario-id 1 --ejemplar-id 1
docker compose exec -T ms-circulacion python manage.py check
docker compose exec -T ms-circulacion python manage.py test circulacion
curl http://127.0.0.1:18083/health/ready/
```
