# Contratos internos REST y concurrencia — Microservicio de Inventario

**Estado:**
- Endpoints internos de `ms-inventario`: **implementados** (`ejemplares/{id}/`, `existencias/consultar/`, `ejemplares/{id}/ficha/`, `ejemplares/resolver/`).
- Endpoint interno de `ms-circulacion` (`POST /api/internal/prestamos/activos/consultar/` y `POST /api/internal/prestamos/verificar-cambio-estado/`): **implementados**.
- Cambio de proveedor de existencias en `ms-catalogo` (`ms-circulacion` → `ms-inventario`): **pendiente en código de Catálogo**.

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

## 4. Endpoints adicionales de Inventario para Circulación (implementados)

### `GET /api/internal/ejemplares/{ejemplar_id}/ficha/`

Obtiene la ficha física del ejemplar enriquecida con los metadatos básicos del libro desde `ms-catalogo`. Admite el parámetro de consulta `?bloquear=1` para ejecutar `select_for_update()` sobre `Ejemplar` mientras se coordina un registro de préstamo.

**Respuesta `200 OK`:**

```json
{
  "ejemplar_id": 1,
  "libro_id": 1,
  "libro": {
    "libro_id": 1,
    "titulo": "Título del libro",
    "isbn": "9780000000001"
  },
  "codigo_inventario": "CATDEMO01-1",
  "estado": "ACTIVO"
}
```

- **Errores:** `403` (clave interna inválida/ausente), `404` (`{"detail": "Ejemplar no encontrado."}`), `503` (Catálogo no disponible).

### `POST /api/internal/ejemplares/resolver/`

Resuelve en lote (1 a 100 enteros positivos) los datos básicos de múltiples ejemplares para listados administrativos de Circulación.

**Solicitud:**

```json
{
  "ejemplares_ids": [1, 2, 999]
}
```

**Respuesta `200 OK`:**

```json
{
  "ejemplares": [
    {
      "ejemplar_id": 1,
      "libro_id": 1,
      "codigo_inventario": "CATDEMO01-1",
      "estado": "ACTIVO"
    }
  ],
  "no_encontrados": [999]
}
```

---

## 5. Contratos requeridos por Inventario a Circulación (implementados)

### `POST /api/internal/prestamos/activos/consultar/` y `POST /api/internal/prestamos/verificar-cambio-estado/`

Permiten a `ms-inventario` consultar si los ejemplares tienen un préstamo activo (`fecha_devolucion` nula, sin importar si está vencido).

**Códigos HTTP en `ms-circulacion` vs `PATCH /api/ejemplares/{ejemplar_id}/` en `ms-inventario`:**
- **Préstamo activo registrado:** `verificar-cambio-estado/` responde `200 OK` (`tiene_prestamo_activo: true`) → `PATCH` en Inventario rechaza con **`400 Bad Request`** (`RN-04`, campo `estado`).
- **Sin préstamo activo:** `verificar-cambio-estado/` responde `200 OK` (`tiene_prestamo_activo: false`) → `PATCH` actualiza el estado y responde **`200 OK`**.
- **Colisión de bloqueo (`ER_LOCK_NOWAIT`, MySQL `3572`):** `verificar-cambio-estado/` responde `503 {"detail": "Registro de préstamo en curso."}` → `CirculacionClient` traduce a **`503 Service Unavailable`** (`"El servicio de Circulación no está disponible temporalmente."`) en `PATCH` sin mutar el estado.
- **Circulación caída, timeout o respuesta inválida:** `PATCH` falla cerrado con **`503 Service Unavailable`** sin mutar el estado.

```mermaid
sequenceDiagram
    participant INV as ms-inventario
    participant CIRC as ms-circulacion

    INV->>CIRC: POST /api/internal/prestamos/verificar-cambio-estado/ (ejemplar_id)
    CIRC-->>INV: 200 OK {prestamos_activos: [{ejemplar_id, tiene_prestamo_activo}]}
    alt tiene_prestamo_activo == true
        INV-->>INV: Rechaza PATCH con 400 (RN-04)
    else Circulacion no disponible o bloqueo en curso
        INV-->>INV: Falla cerrado con 503 sin mutar estado
    end
```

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

Ante indisponibilidad de Circulación o respuesta incompleta, Inventario **nunca** asume `tiene_prestamo_activo = false` y responde `HTTP 503`.

---

## 6. Concurrencia distribuida: implementación actual y propuesta futura

En bases de datos separadas (`db_inventario` y `db_circulacion`), `transaction.atomic()` + `select_for_update()` en un solo servicio **no** protege operaciones concurrentes en el otro servicio.

- **Mecanismo actualmente implementado en `dev`:**
  - `ms-circulacion` mantiene `ControlEjemplar`, `UNIQUE(ejemplar_activo_id)` en `Prestamo` y consulta `/api/internal/ejemplares/{id}/ficha/?bloquear=1` al registrar préstamos.
  - `ms-inventario` bloquea `Ejemplar` (`select_for_update()`) y consulta `/api/internal/prestamos/verificar-cambio-estado/` (con `nowait=True` sobre `ControlEjemplar`) antes de cambiar a `MANTENIMIENTO` o `BAJA`.
- **Propuesta futura si se requiere reserva explícita con compensación:** tabla `ReservaEjemplar` con `TTL`, `idempotency_key` y reconciliación ante incertidumbre (sin liberar automáticamente por TTL si existe duda sobre si el préstamo se registró en `db_circulacion`). La validación multihilo integral en el entorno conjunto permanece pendiente.
