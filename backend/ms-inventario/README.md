# Microservicio de Inventario

Inventario es propietario de los ejemplares físicos (`Ejemplar`), almacenados en su propia base de datos `db_inventario`. No comparte tablas ni llaves foráneas con Catálogo, Identidad ni Circulación.

## Estado actual (Issue #16 — Infraestructura y modelo base)

- Modelo implementado: `inventario.Ejemplar` (`ejemplar_id`, `libro_id` lógico positivo, `codigo_inventario` único de hasta 15 caracteres, `estado` físico en `ACTIVO`, `MANTENIMIENTO`, `BAJA`).
- Endpoints activos únicamente para infraestructura:
  - `GET /health/live/`
  - `GET /health/ready/`
- Pendiente de bloques posteriores: seed de demostración, administración de ejemplares y contratos REST internos/públicos.

## Contratos internos pendientes de implementar

### 1. Consulta de ejemplar requerida por `ms-circulacion`

```http
GET /api/internal/ejemplares/{ejemplar_id}/
X-Internal-Service-Key: <INVENTARIO_INTERNAL_API_KEY>
```

Respuesta mínima esperada:

```json
{
  "ejemplar_id": 1,
  "estado": "ACTIVO",
  "disponible": true
}
```

La disponibilidad real dependerá tanto del estado físico en `db_inventario` como de la consulta de préstamos activos en `ms-circulacion`.

### 2. Consulta de existencias por lote requerida actualmente por `ms-catalogo`

```http
POST /api/internal/existencias/consultar/
X-Internal-Service-Key: <CLAVE_INTERNA_ACORDADA>
```

Mantiene el formato de solicitud/respuesta ya consumido por Catálogo (`{"libros_ids": [...]}` -> `{"existencias": [{"libro_id": ..., "stock_total": ..., "stock_disponible": ...}]}`), quedando pendiente coordinar con el responsable de Catálogo el cambio de proveedor desde `ms-circulacion` hacia `ms-inventario`.
