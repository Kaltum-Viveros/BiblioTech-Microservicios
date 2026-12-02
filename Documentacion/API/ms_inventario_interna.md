# Contratos internos REST y concurrencia — Microservicio de Inventario

**Estado:**
- Endpoints internos de `ms-inventario`: **implementados** (verificados con pruebas automatizadas y mocks de Circulación).
- Endpoint requerido a `ms-circulacion` (`POST /api/internal/prestamos/activos/consultar/`): **propuesto y pendiente de aprobación e implementación** por el responsable de Circulación.
- Cambio de proveedor de existencias en `ms-catalogo` (`ms-circulacion` → `ms-inventario`): **propuesto y pendiente de coordinación** con el responsable de Catálogo.

---

## 1. Seguridad de la API interna de Inventario

- **Base interna Docker:** `http://ms-inventario:8000/api/internal/`
- **Puerto local de depuración:** `http://127.0.0.1:18084/api/internal/`
- **Autenticación:** `X-Internal-Service-Key: <INVENTARIO_INTERNAL_API_KEY>` (mínimo 16 caracteres, comparación con `constant_time_compare`).
- Un token `Bearer` de usuario **no** sustituye la clave interna.
- Nginx bloquea `/api/internal/` y `/internal/` con `HTTP 404` desde el Gateway público.

---

## 2. Contrato ofrecido por Inventario a Circulación

### `GET /api/internal/ejemplares/{ejemplar_id}/`

Consulta el estado físico y la disponibilidad real de un ejemplar para préstamo.

**Respuesta `200 OK`:**

```json
{
  "ejemplar_id": 1,
  "estado": "ACTIVO",
  "disponible": true
}
```

**Reglas de respuesta:**
- Si `estado` es `MANTENIMIENTO` o `BAJA`, devuelve `disponible: false` sin requerir consulta externa.
- Si `estado` es `ACTIVO`, consulta a `ms-circulacion` si tiene préstamo activo (`fecha_devolucion` nula, aunque esté vencido).
  - Con préstamo activo → `disponible: false`.
  - Sin préstamo activo → `disponible: true`.
- **Errores:** `403` (clave interna inválida/ausente), `404` (`{"detail": "Ejemplar no encontrado."}`), `405` (método no permitido), `503` (Circulación no disponible o respuesta inválida al consultar un ejemplar `ACTIVO`).

---

## 3. Contrato ofrecido por Inventario a Catálogo

### `POST /api/internal/existencias/consultar/`

Calcula `stock_total` y `stock_disponible` por lote de libros, conservando exactamente el formato que ya consume `CirculacionClient` en `ms-catalogo`.

**Solicitud:**

```json
{
  "libros_ids": [1, 2]
}
```

- `libros_ids`: obligatorio, lista no vacía de 1 a 100 enteros positivos (sin booleanos ni cadenas). Los duplicados se deduplican preservando el primer orden de aparición.

**Respuesta `200 OK`:**

```json
{
  "existencias": [
    {
      "libro_id": 1,
      "stock_total": 3,
      "stock_disponible": 2
    },
    {
      "libro_id": 2,
      "stock_total": 0,
      "stock_disponible": 0
    }
  ]
}
```

**Reglas de cálculo:**
- `stock_total`: ejemplares cuyo `estado` no sea `BAJA` (incluye `ACTIVO` y `MANTENIMIENTO`).
- `stock_disponible`: ejemplares con `estado == ACTIVO` y sin préstamo activo en `ms-circulacion`. Nunca supera `stock_total`.
- Un libro sin ejemplares aparece explícitamente con `0` y `0`.
- **Errores:** `400` (lista faltante, vacía, > 100 elementos o IDs inválidos), `403` (clave interna inválida/ausente), `405`, `503` (Circulación no disponible cuando existen ejemplares `ACTIVO` por verificar).

---

## 4. Contrato requerido por Inventario a Circulación (pendiente)

### `POST /api/internal/prestamos/activos/consultar/`

Permite a `ms-inventario` consultar en un solo viaje por lote (hasta 100 ejemplares) cuáles copias tienen un préstamo activo (`fecha_devolucion` nula, sin importar si está vencido).

**Cabeceras:** `X-Internal-Service-Key: <CIRCULACION_INTERNAL_API_KEY>`, `Content-Type: application/json`.

**Solicitud:**

```json
{
  "ejemplares_ids": [1, 2, 3]
}
```

**Respuesta `200 OK`:**

```json
{
  "prestamos_activos": [
    {"ejemplar_id": 1, "tiene_prestamo_activo": true},
    {"ejemplar_id": 2, "tiene_prestamo_activo": false},
    {"ejemplar_id": 3, "tiene_prestamo_activo": false}
  ]
}
```

Debe incluir una entrada explícita para **todos** los `ejemplares_ids` solicitados; las omisiones se tratan como error de contrato (`503`). Ante indisponibilidad de Circulación, Inventario **nunca** asume `tiene_prestamo_activo = false`.

---

## 5. Estrategia propuesta de concurrencia distribuida

En bases de datos separadas (`db_inventario` y `db_circulacion`), `transaction.atomic()` + `select_for_update()` en un solo servicio **no** protege operaciones concurrentes en el otro servicio.

### Mecanismo propuesto (reserva atómica con TTL e idempotencia)

1. **Propiedad de la exclusión mutua:** `ms-inventario` controla la exclusión sobre cada `ejemplar_id` mediante una tabla local `ReservaEjemplar` (con restricción de unicidad para reserva activa por ejemplar y TTL corto, p. ej. 30 s) bajo `select_for_update()`.
2. **Registro de préstamo (dos préstamos simultáneos sobre el mismo ejemplar):**
   - `ms-circulacion` solicita `POST /api/internal/ejemplares/{ejemplar_id}/reservar/` enviando `idempotency_key` antes de insertar el `Prestamo`.
   - Dos solicitudes concurrentes compiten por el bloqueo de fila en `db_inventario`: solo una crea la reserva (`200`), la segunda recibe `409 Conflict`.
   - `ms-circulacion` inserta el `Prestamo` usando su propia clave idempotente y confirma o libera la reserva (`confirmar-reserva` / `liberar-reserva`).
3. **Cambio concurrente a `MANTENIMIENTO` o `BAJA`:**
   - `ms-inventario` bloquea la fila de `Ejemplar` (`select_for_update()`), verifica ausencia de reserva activa en `db_inventario` y consulta préstamos activos en `ms-circulacion` antes de actualizar el estado.
4. **Fallos, timeouts, reconciliación e idempotencia:**
   - Si `ms-circulacion` falla tras reservar y antes de intentar crear el préstamo, llama explícitamente a `liberar-reserva` (compensación).
   - **Regla de seguridad ante incertidumbre:** el vencimiento del TTL de una reserva **nunca** debe liberar automáticamente el ejemplar como disponible si existe incertidumbre sobre si el préstamo llegó a registrarse en `db_circulacion` (por ejemplo, timeout o caída de red tras enviar la escritura).
   - Al vencer el TTL sin confirmación ni liberación explícita, la reserva pasa a estado pendiente de reconciliación (bloqueada y no reutilizable) hasta que un proceso de reconciliación consulte a `ms-circulacion` (usando `idempotency_key` y/o préstamos activos) y confirme con certeza si el préstamo fue registrado o no; solo si se confirma que no existe préstamo se libera la reserva.
   - Si `ms-circulacion` reintenta por timeout, la `idempotency_key` evita reservas y préstamos duplicados.
5. **Devoluciones:** `ms-circulacion` registra `fecha_devolucion` atómicamente en `db_circulacion`; la disponibilidad en Inventario se refleja de inmediato al consultar préstamos activos sin almacenar `PRESTADO`.

### Cambios requeridos en Circulación y pruebas necesarias

- **Cambios en `ms-circulacion`:** implementar `POST /api/internal/prestamos/activos/consultar/`, usar `idempotency_key` en préstamos y consumir el flujo reservar/confirmar/liberar.
- **Pruebas que demostrarán la solución:** pruebas multihilo reales (`TransactionTestCase` / hilos HTTP concurrentes) para doble préstamo simultáneo, préstamo concurrente con `PATCH` a `MANTENIMIENTO`/`BAJA` y expiración/compensación de reservas fallidas.
- **Estado actual:** hasta que Circulación implemente estos contratos, las transiciones hacia `MANTENIMIENTO` y `BAJA` permanecen bloqueadas con `HTTP 503`.
