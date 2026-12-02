# Microservicio de Inventario

Inventario es propietario de los ejemplares físicos (`Ejemplar`), almacenados en su propia base de datos `db_inventario`. No comparte tablas ni llaves foráneas con Catálogo, Identidad ni Circulación.

## Estado actual (Issue #16)

- Modelo implementado: `inventario.Ejemplar` (`ejemplar_id`, `libro_id` lógico positivo, `codigo_inventario` único de hasta 15 caracteres, `estado` físico en `ACTIVO`, `MANTENIMIENTO`, `BAJA`).
- Comando de carga de demostración implementado: `python manage.py seed_inventario_demo`.
- Endpoints activos de infraestructura:
  - `GET /health/live/`
  - `GET /health/ready/`
- Pendiente de bloques posteriores: administración pública de ejemplares, cálculo de disponibilidad y contratos REST internos/públicos.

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

### Estrategia de resolución de libros

El contrato REST interno existente de Catálogo (`POST /api/internal/libros/resolver/`) resuelve referencias por `libro_id` numérico, no por ISBN. Para preservar el desacoplamiento sin acceder a `db_catalogo` ni modificar `ms-catalogo`:

1. El propio servicio `ms-catalogo` genera un manifiesto JSON de solo lectura con sus pares reales `libro_id` e `isbn` (sin asumir IDs consecutivos ni iniciados en `1`).
2. `seed_inventario_demo` recibe el manifiesto explícitamente mediante `--catalogo-manifest <ruta | ->`, valida que estén presentes los 15 ISBN deterministas del catálogo demo y consulta `POST /api/internal/libros/resolver/` con `X-Internal-Service-Key` para confirmar que cada `libro_id` existe en Catálogo y coincide exactamente con su ISBN esperado.
3. Si Catálogo no responde, reporta algún `libro_id` en `no_encontrados` o presenta un desajuste de ISBN, el comando aborta antes de escribir en `db_inventario`.

### Escenarios de demostración generados

Reproduce los cinco perfiles por módulo `(indice - 1) % 5` del seed original aplicado a los 15 libros de `seed_catalogo_demo` (`CATDEMO{i:02d}-{j}`, máximo 11 caracteres):

- **Perfil 0 (libros 1, 6, 11):** 4 ejemplares (`ACTIVO`, `ACTIVO`, `MANTENIMIENTO`, `BAJA`).
- **Perfil 1 (libros 2, 7, 12):** 2 ejemplares (`ACTIVO`, `ACTIVO`).
- **Perfil 2 (libros 3, 8, 13):** 1 ejemplar (`MANTENIMIENTO`).
- **Perfil 3 (libros 4, 9, 14):** 1 ejemplar (`BAJA`).
- **Perfil 4 (libros 5, 10, 15):** 0 ejemplares (libros sin copias físicas).

Total esperado: **24 ejemplares** distribuidos en **12 libros con ejemplares** y **3 libros sin ejemplares** (`12 ACTIVO`, `6 MANTENIMIENTO`, `6 BAJA`).

### Comportamiento ante registros existentes y conflictos

- **Idempotencia:** utiliza `get_or_create` por `codigo_inventario`. En ejecuciones posteriores conserva los ejemplares existentes sin sobrescribir su `estado` actual.
- **Conflictos y atomicidad:** si un código `CATDEMO...` ya existe asociado a un `libro_id` distinto al esperado, lanza `CommandError` dentro de `transaction.atomic()` y revierte toda la operación para evitar cargas parciales.

## Pruebas automatizadas

```bash
docker compose exec -T ms-inventario python manage.py test inventario.tests -v 2
```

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
