# Contratos internos y dependencias — MS Circulación

**Arquitectura definitiva:** `ms-circulacion` es uno de los **cuatro microservicios independientes** de BiblioTech (`ms-identidad`, `ms-catalogo`, `ms-circulacion` y `ms-inventario`), con base de datos exclusiva `db_circulacion` y puerto local de depuración `18083`.

---

## 1. Propiedad de entidades y referencias lógicas

- **Entidades propias (`db_circulacion`):** `Prestamo`, `Sancion`, `ControlLector`, `ControlEjemplar`.
- **Referencias lógicas remotas (sin llaves foráneas físicas entre bases):**
  - `Prestamo.ejemplar_id` y `Prestamo.ejemplar_activo_id` (`UNIQUE`) → referencia a `Ejemplar` en `ms-inventario` (`db_inventario`).
  - `Prestamo.usuario_id` y `ControlLector.usuario_id` → referencia a `Usuario` en `ms-identidad` (`db_identidad`).

```mermaid
flowchart LR
    GW["API Gateway Nginx (8000)"] -->|"/api/prestamos/, /api/devoluciones/, /api/sanciones/"| CIRC["ms-circulacion (18083)"]
    CIRC --> DBCIRC[("db_circulacion: Prestamo, Sancion, ControlLector, ControlEjemplar")]
    CIRC -->|"REST interno: tokens, lectores, usuario"| ID["ms-identidad (18081)"]
    CIRC -->|"REST interno: ficha, resolver, disponibilidad"| INV["ms-inventario (18084)"]
    INV -->|"REST interno: activos, verificar-cambio-estado"| CIRC
```

---

## 2. Seguridad interna y pública

- **Base interna Docker:** `http://ms-circulacion:8000/api/internal/` (`X-Internal-Service-Key: <CIRCULACION_INTERNAL_API_KEY>`, mínimo 16 caracteres).
- **Rutas públicas:** autenticación Bearer delegada en `ms-identidad` (`CirculacionTokenAuthentication`) y permisos `IsBibliotecario` / dueño de sanciones personales. Nginx bloquea `/api/internal/` con `HTTP 404`.

---

## 3. Contratos internos expuestos por `ms-circulacion`

### 3.1 `POST /api/internal/prestamos/activos/consultar/`

Consulta por lote (1 a 100 enteros positivos) qué ejemplares tienen un préstamo activo (`fecha_devolucion` nula, aunque esté vencido).

**Solicitud:**

```json
{
  "ejemplares_ids": [1, 2]
}
```

**Respuesta `200 OK`:**

```json
{
  "prestamos_activos": [
    {"ejemplar_id": 1, "tiene_prestamo_activo": true},
    {"ejemplar_id": 2, "tiene_prestamo_activo": false}
  ]
}
```

### 3.2 `POST /api/internal/prestamos/verificar-cambio-estado/`

Verifica un único `ejemplar_id` (`min_length=1, max_length=1`) para autorizar un cambio de estado físico en `ms-inventario`. Dentro de `transaction.atomic()`, ejecuta `ControlEjemplar.objects.select_for_update(nowait=True).filter(pk=ids[0])`:
- **Sin préstamo activo:** `200 OK` con `{"prestamos_activos": [{"ejemplar_id": id, "tiene_prestamo_activo": false}]}` (también si aún no existe fila en `ControlEjemplar`, pues `filter` no crea ni bloquea fila inexistente).
- **Con préstamo activo registrado (`fecha_devolucion` nula):** `200 OK` con `{"prestamos_activos": [{"ejemplar_id": id, "tiene_prestamo_activo": true}]}`.
- **Colisión de bloqueo (`ER_LOCK_NOWAIT`, código MySQL `3572`):** `503 Service Unavailable` con `{"detail": "Registro de préstamo en curso."}` cuando un registro de préstamo concurrente retiene el bloqueo de `ControlEjemplar`.

**Semántica real de estas rutas:** ambos contratos reciben `ejemplares_ids` y responden `tiene_prestamo_activo` **por ejemplar físico**. No son una consulta de préstamos activos por `usuario_id`. El comportamiento del cambio de rol en Identidad se documenta en [contratos REST 1.3](contratos_rest_1_3.md#6-comportamiento-del-cambio-de-rol-en-identidad).

## 3.3 Secuencia de concurrencia distribuida entre Circulación e Inventario

1. **Registro de préstamo (`ms-circulacion`):** dentro de `transaction.atomic()` adquiere `ControlLector` (`select_for_update().get_or_create`) y `ControlEjemplar` (`select_for_update().get_or_create`) en `db_circulacion`. Luego llama a `GET /api/internal/ejemplares/{id}/ficha/?bloquear=1` en `ms-inventario`, donde Inventario ejecuta un bloqueo puntual `Ejemplar.select_for_update()` que espera cualquier `PATCH` en curso y se libera al responder el HTTP GET. Finalmente inserta `Prestamo` con `UNIQUE(ejemplar_activo_id)`.
2. **Cambio de estado físico (`ms-inventario`):** dentro de `transaction.atomic()` bloquea `Ejemplar` (`select_for_update()`) en `db_inventario` y llama a `POST /api/internal/prestamos/verificar-cambio-estado/` con `nowait=True` sobre `ControlEjemplar`, evitando esperas circulares (deadlocks) frente al `?bloquear=1` de Circulación.
3. **Consideración de concurrencia:** si aún no existe fila en `ControlEjemplar`, `filter(pk=ids[0])` en `verificar-cambio-estado` no bloquea fila; además, el control real usa bloqueos en cada base y la respuesta REST entre servicios; una transacción local no bloquea simultáneamente las dos bases.

---

## 4. Contratos externos consumidos por `ms-circulacion`

### 4.1 Hacia `ms-inventario` (`INVENTARIO_INTERNAL_BASE_URL`)

```mermaid
sequenceDiagram
    participant CIRC as ms-circulacion
    participant INV as ms-inventario
    participant ID as ms-identidad

    CIRC->>ID: GET /api/internal/usuarios/{id}/?ficha=1
    ID-->>CIRC: 200 OK (datos y rol del lector)
    CIRC->>INV: GET /api/internal/ejemplares/{id}/ficha/?bloquear=1
    INV-->>CIRC: 200 OK (estado físico y datos del libro)
    CIRC->>CIRC: transaction.atomic() + ControlLector + ControlEjemplar + Prestamo
```

- `GET /api/internal/ejemplares/{ejemplar_id}/ficha/[?bloquear=1]`: obtiene ficha física y datos del libro; con `bloquear=1` espera cualquier cambio de estado en curso en Inventario.
- `GET /api/internal/ejemplares/{ejemplar_id}/`: consulta disponibilidad tras el préstamo o lectura de estado en devoluciones.
- `POST /api/internal/ejemplares/resolver/`: resuelve en lote ejemplares para historial administrativo y sanciones.

### 4.2 Hacia `ms-identidad` (`IDENTIDAD_INTERNAL_BASE_URL`)

- `POST /api/internal/auth/validar/`: validación de tokens Bearer.
- `GET /api/internal/lectores/?q=...&limite=...`: búsqueda de lectores elegibles (`estudiante`, `docente`).
- `GET /api/internal/usuarios/{usuario_id}/?ficha=1`: ficha del lector para elegibilidad y registro.

---

## 5. Endpoints públicos registrados en `circulacion/urls.py`

- `GET /api/prestamos/mios/` (`IsEstudianteODocente`, paginación `page_size=8` máx. `20`, parámetro `filtro`, `resumen` y `estado_cuenta`)
- `GET /api/sanciones/mias/` (`IsEstudianteODocente`, paginación `page_size=10` máx. `50`, parámetros `tipo` y `estado`, `resumen`)
- `GET /api/prestamos/seleccion/usuarios/` (búsqueda de lectores)
- `GET /api/prestamos/elegibilidad/` (validación previa de elegibilidad)
- `GET, POST /api/prestamos/` (historial administrativo paginado y registro de préstamo)
- `GET, POST /api/prestamos/{prestamo_id}/devolucion/` (consulta de comprobante y registro de devolución; si la devolución confirma pero falla la lectura posterior de estado en Inventario, responde `503` con `codigo: "DEVOLUCION_REGISTRADA_ESTADO_NO_DISPONIBLE"`)
- `GET /api/devoluciones/prestamos-activos/` (búsqueda de préstamos activos para devolución)
- `GET /api/sanciones/` y `GET /api/sanciones/{sancion_id}/` (consulta administrativa de sanciones)
- `POST /api/sanciones/{sancion_id}/pago/` (registro de pago total)
- `GET /api/usuarios/{usuario_id}/sanciones/` (sanciones por usuario: ruta definida por Circulación, no incluida entre las expresiones públicas del gateway)
