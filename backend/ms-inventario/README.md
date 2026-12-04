# Microservicio de Inventario

Inventario es propietario de los ejemplares físicos (`Ejemplar`), almacenados en su propia base de datos `db_inventario`. No comparte tablas ni llaves foráneas con Catálogo, Identidad ni Circulación.

## Estado actual (Issue #16 y #17)

- **Modelo implementado:** `inventario.Ejemplar` (`ejemplar_id`, `libro_id` lógico positivo, `codigo_inventario` único de hasta 15 caracteres, `estado` físico en `ACTIVO`, `MANTENIMIENTO`, `BAJA`).
- **Seguridad:** autenticación Bearer opaca delegada en `ms-identidad` (`InventarioTokenAuthentication`), permiso administrativo `IsBibliotecario` y permiso interno `IsInventarioInternalService` (`X-Internal-Service-Key`).
- **Infraestructura de salud:** `GET /health/live/` y `GET /health/ready/`.
- **Puerto local de depuración:** `http://127.0.0.1:18084`
- **API Gateway (Nginx):** enruta `/api/ejemplares/` y `/api/ejemplares/{ejemplar_id}/` (manteniendo `/api/internal/` bloqueado con `HTTP 404`).

## Administración de ejemplares (bloque independiente de Circulación)

Todas las rutas administrativas exigen:
- `Authorization: Bearer <token>` validado remotamente contra `ms-identidad`.
- Rol `bibliotecario` (`HTTP 401` sin token o con token inválido/revocado; `HTTP 403` para `estudiante` o `docente`; `HTTP 503` si Identidad o Catálogo no están disponibles).

| Método | Ruta | Estado actual | Permisos |
|---|---|---|---|
| `GET` | `/api/ejemplares/` | Operativo (consulta lote de libros en Catálogo) | `IsAuthenticated`, `IsBibliotecario` |
| `POST` | `/api/ejemplares/` | Operativo (valida existencia real del libro en Catálogo) | `IsAuthenticated`, `IsBibliotecario` |
| `GET` | `/api/ejemplares/{ejemplar_id}/` | Operativo (enriquece `libro` vía Catálogo) | `IsAuthenticated`, `IsBibliotecario` |
| `PATCH` | `/api/ejemplares/{ejemplar_id}/` | Operativo: valida préstamos activos en `ms-circulacion` (`RN-04`, devuelve `400` si hay préstamo activo, `503` si Circulación no responde) | `IsAuthenticated`, `IsBibliotecario` |
| `DELETE` | `/api/ejemplares/{ejemplar_id}/` | No implementado (`HTTP 405 Method Not Allowed`) | — |

### Filtros y paginación en `GET /api/ejemplares/`

- `libro_id` (entero positivo)
- `estado` (`ACTIVO`, `MANTENIMIENTO`, `BAJA`)
- `codigo_inventario` (coincidencia parcial insensible a mayúsculas)
- `page` (predeterminado `1`), `page_size` (predeterminado `10`, máximo `100`)

### Ejemplo de listado (`GET /api/ejemplares/?libro_id=1`)

```json
{
  "count": 4,
  "next": null,
  "previous": null,
  "results": [
    {
      "ejemplar_id": 1,
      "libro_id": 1,
      "libro": {
        "libro_id": 1,
        "titulo": "Arquitectura de software: fundamentos",
        "isbn": "9780000000019"
      },
      "codigo_inventario": "CATDEMO01-1",
      "estado": "ACTIVO"
    }
  ]
}
```

### Ejemplo de registro (`POST /api/ejemplares/`)

Solicitud:
```json
{
  "libro_id": 1,
  "codigo_inventario": "CAS-003"
}
```

Respuesta (`HTTP 201 Created`, asigna `ACTIVO` por defecto si se omite `estado`):
```json
{
  "ejemplar_id": 25,
  "libro_id": 1,
  "libro": {
    "libro_id": 1,
    "titulo": "Arquitectura de software: fundamentos",
    "isbn": "9780000000019"
  },
  "codigo_inventario": "CAS-003",
  "estado": "ACTIVO"
}
```

### Dependencias de Catálogo

- `POST /api/ejemplares/` valida existencia real del libro mediante `GET /api/internal/libros/{libro_id}/` (`404` de Catálogo → `HTTP 400`; fallo o timeout → `HTTP 503` sin crear registros).
- `GET /api/ejemplares/` resuelve los metadatos bibliográficos de toda la página en una sola llamada por lote mediante `POST /api/internal/libros/resolver/`.

### Reglas de cambio de estado y limitaciones vigentes

1. **`PATCH /api/ejemplares/{ejemplar_id}/` hacia `MANTENIMIENTO` o `BAJA`:** consulta `POST /api/internal/prestamos/verificar-cambio-estado/` en `ms-circulacion`. Rechaza con `HTTP 400` (`RN-04`) si tiene préstamo activo y falla cerrado con `HTTP 503` si Circulación no está disponible o hay registro de préstamo en curso.
2. **Eliminación física de ejemplares:** prohibida por **RN-04** / **RN-20** (`DELETE` responde `HTTP 405`; en capa de servicios `eliminar_ejemplar` responde `503`).
3. **Sustitución de `libro_id` o `codigo_inventario` vía `PATCH`:** rechazada con `HTTP 400` por contrato (`EjemplarCambioEstadoSerializer` admite únicamente `estado`).
4. **Cálculo de disponibilidad real y existencias por libro:** implementado mediante `CirculacionClient` (`POST /api/internal/prestamos/activos/consultar/`); nunca se asume que `estado="ACTIVO"` equivale a disponible para préstamo.

## Datos de demostración (`seed_inventario_demo`)

### Requisitos previos

1. Tener en ejecución y saludables `db-catalogo`, `ms-catalogo`, `db-inventario` y `ms-inventario`.
2. Tener aplicadas las migraciones de ambos servicios (`migrate`).
3. Tener configuradas en `ms-inventario` las variables `CATALOGO_INTERNAL_BASE_URL` y `CATALOGO_INTERNAL_API_KEY` (con al menos 16 caracteres) compartidas con `ms-catalogo`.

### Orden de inicialización

1. Cargar primero la bibliografía de demostración en Catálogo:
   ```bash
   docker compose exec -T ms-catalogo python manage.py seed_catalogo_demo
   ```
2. Generar el manifiesto de solo lectura desde Catálogo y ejecutar el seed en Inventario:

   **Desde PowerShell:**
   ```powershell
   $manifest = docker compose exec -T ms-catalogo python -c "import os, django, json; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); django.setup(); from catalogo.models import Libro; print(json.dumps(list(Libro.objects.order_by('libro_id').values('libro_id', 'isbn'))))"
   $manifest | docker compose exec -T ms-inventario python manage.py seed_inventario_demo --catalogo-manifest -
   ```

   **Desde Bash / Git Bash:**
   ```bash
   docker compose exec -T ms-catalogo python -c "import os, django, json; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); django.setup(); from catalogo.models import Libro; print(json.dumps(list(Libro.objects.order_by('libro_id').values('libro_id', 'isbn'))))" \
     | docker compose exec -T ms-inventario python manage.py seed_inventario_demo --catalogo-manifest -
   ```

### Escenarios de demostración generados

- 24 ejemplares (`12 ACTIVO`, `6 MANTENIMIENTO`, `6 BAJA`) asociados a 12 libros con copias y 3 libros sin ejemplares (`CATDEMO{i:02d}-{j}`).
- Idempotente vía `get_or_create` sobre `codigo_inventario`, sin sobrescribir estados existentes y con rollback atómico ante conflictos.

## Pruebas automatizadas

```bash
docker compose exec -T ms-inventario python manage.py check
docker compose exec -T ms-inventario python manage.py makemigrations --check --dry-run
docker compose exec -T ms-inventario python manage.py test inventario.tests -v 2
```

## Contratos internos REST

Documentación detallada y estrategia de concurrencia distribuida en [`Documentacion/API/ms_inventario_interna.md`](../../Documentacion/API/ms_inventario_interna.md).

### 1. Consulta de ejemplar para `ms-circulacion` (implementado)

```http
GET /api/internal/ejemplares/{ejemplar_id}/
X-Internal-Service-Key: <INVENTARIO_INTERNAL_API_KEY>
```

Devuelve `200` (`{"ejemplar_id": 1, "estado": "ACTIVO", "disponible": true}`), `404` si no existe o `503` si el ejemplar es `ACTIVO` y Circulación no responde.

### 2. Consulta de existencias por lote para `ms-catalogo` (implementado)

```http
POST /api/internal/existencias/consultar/
X-Internal-Service-Key: <INVENTARIO_INTERNAL_API_KEY>
```

Conserva el formato `{"libros_ids": [...]}` → `{"existencias": [{"libro_id": ..., "stock_total": ..., "stock_disponible": ...}]}`. Pendiente de coordinar el cambio de proveedor en `ms-catalogo`.

### 3. Ficha física de ejemplar para `ms-circulacion` (implementado)

```http
GET /api/internal/ejemplares/{ejemplar_id}/ficha/[?bloquear=1]
X-Internal-Service-Key: <INVENTARIO_INTERNAL_API_KEY>
```

### 4. Resolución en lote de ejemplares para `ms-circulacion` (implementado)

```http
POST /api/internal/ejemplares/resolver/
X-Internal-Service-Key: <INVENTARIO_INTERNAL_API_KEY>
```

### 5. Contratos consumidos desde `ms-circulacion` (implementado)

```http
POST /api/internal/prestamos/activos/consultar/
POST /api/internal/prestamos/verificar-cambio-estado/
X-Internal-Service-Key: <CIRCULACION_INTERNAL_API_KEY>
```

Ver detalle completo en [ms_inventario_interna.md](../../Documentacion/API/ms_inventario_interna.md).
