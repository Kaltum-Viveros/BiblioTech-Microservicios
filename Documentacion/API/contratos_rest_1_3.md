# 1.3 — Contratos REST entre los microservicios de BiblioTech

**Issue:** [#4 — Definir los contratos de comunicación REST](https://github.com/Kaltum-Viveros/BiblioTech-Microservicios/issues/4)
**Arquitectura:** cuatro microservicios Django/DRF, API Gateway Nginx y frontend Angular.
**Criterio documental:** se describen exclusivamente rutas, mensajes, permisos y comportamientos definidos en los servicios; no se establecen endpoints hipotéticos.

## 1. Servicios y propiedad de datos

| Servicio | Datos propios | Puerto local de desarrollo |
|---|---|---|
| `ms-identidad` | Usuarios, roles y tokens | `127.0.0.1:18081` |
| `ms-catalogo` | Libros, autores y categorías | `127.0.0.1:18082` |
| `ms-inventario` | Ejemplares, estados y existencias | `127.0.0.1:18084` |
| `ms-circulacion` | Préstamos, devoluciones, multas, sanciones y bloqueos | `127.0.0.1:18083` |

Los servicios se comunican por HTTP en la red `api` de Docker con el DNS `http://ms-<servicio>:8000`. Cada base MySQL pertenece exclusivamente a su servicio. El navegador usa `http://localhost:8000/api` a través de Nginx; no llama a las API internas ni recibe claves entre servicios.

```mermaid
flowchart LR
    UI[Angular] --> GW[Nginx]
    GW --> ID[Identidad]
    GW --> CAT[Catálogo]
    GW --> INV[Inventario]
    GW --> CIRC[Circulación]
    CAT -->|Validación de token| ID
    CAT -->|Existencias por libro| INV
    INV -->|Validación de token| ID
    INV -->|Validación de libros| CAT
    INV -->|Préstamos activos por ejemplar| CIRC
    CIRC -->|Validación de token y lectores| ID
    CIRC -->|Fichas de ejemplar| INV
```

## 2. Contratos REST internos existentes

Todas las rutas de esta tabla llevan el prefijo `/api/internal/` **en el proveedor**. El header `X-Internal-Service-Key` debe contener **la clave del proveedor**, no la del consumidor.

| Consumidor → proveedor | Método y ruta | Petición | Respuesta HTTP 200 |
|---|---|---|---|
| Catálogo, Inventario y Circulación → Identidad | `POST auth/validar/` | `{"token":"<token>"}` | `{"valido":true/false,"usuario":{...}/null,"expira_en":"ISO-8601"/null}` |
| Circulación → Identidad | `GET lectores/?q=ana&limite=10` | `q`: texto de 1 a 100; `limite`: 1 a 20, predeterminado 10 | `{"count":1,"results":[{...usuario y rol...}]}` |
| Circulación → Identidad | `GET usuarios/{usuario_id}/?ficha=1` | ID de usuario | `usuario_id`, `nombre`, `email`, `direccion`, `telefono`, `rol` |
| Circulación → Identidad | `POST usuarios/resolver/?ficha=1` | `{"usuarios_ids":[1,2]}` | `{"usuarios":[...],"no_encontrados":[...]}` |
| Inventario → Catálogo | `GET libros/{libro_id}/` | ID de libro | `libro_id`, `titulo`, `isbn`, `fecha_publicacion` |
| Inventario → Catálogo | `POST libros/resolver/` | `{"libros_ids":[1,2]}` | `{"libros":[...],"no_encontrados":[...]}` |
| Catálogo → Inventario | `POST existencias/consultar/` | `{"libros_ids":[1,2]}` | `{"existencias":[{"libro_id":1,"stock_total":3,"stock_disponible":2},...]}` |
| Circulación → Inventario | `GET ejemplares/{ejemplar_id}/` | ID de ejemplar | `ejemplar_id`, `estado`, `disponible` |
| Circulación → Inventario | `GET ejemplares/{ejemplar_id}/ficha/?bloquear=1` | ID de ejemplar | `ejemplar_id`, `libro_id`, `libro`, `codigo_inventario`, `estado` |
| Circulación → Inventario | `POST ejemplares/resolver/` | `{"ejemplares_ids":[1,2]}` | `{"ejemplares":[...],"no_encontrados":[...]}` |
| Inventario → Circulación | `POST prestamos/activos/consultar/` | `{"ejemplares_ids":[1,2]}` | `{"prestamos_activos":[{"ejemplar_id":1,"tiene_prestamo_activo":true},...]}` |
| Inventario → Circulación | `POST prestamos/verificar-cambio-estado/` | `{"ejemplares_ids":[1]}` | `prestamos_activos` con la misma forma, validando un solo ejemplar |

### 2.1 Validación de tokens y búsqueda de lectores

`POST /api/internal/auth/validar/` devuelve `HTTP 200` también para un token inválido, con `valido:false`, `usuario:null` y `expira_en:null`. La autorización depende del valor de `valido` y del rol; el HTTP 200 por sí solo no concede permisos. `GET /api/internal/lectores/` busca por coincidencia parcial de nombre o correo exclusivamente entre estudiantes y docentes; `count` corresponde a la cantidad devuelta en `results` tras aplicar el límite.

### 2.2 Libros, ejemplares y existencias

Los campos `libro_id`, `usuario_id` y `ejemplar_id` son referencias lógicas entre bases, no claves foráneas SQL entre microservicios. Las consultas por lotes reciben hasta 100 identificadores positivos, según los serializadores de cada proveedor. Catálogo solicita existencias a `ms-inventario`, **no** a Circulación:

```http
POST http://ms-inventario:8000/api/internal/existencias/consultar/
Content-Type: application/json
X-Internal-Service-Key: <INVENTARIO_INTERNAL_API_KEY>
```

```json
{"libros_ids":[1,2]}
```

```json
{
  "existencias": [
    {"libro_id":1,"stock_total":3,"stock_disponible":2},
    {"libro_id":2,"stock_total":0,"stock_disponible":0}
  ]
}
```

Inventario excluye del stock total los ejemplares en estado `BAJA`; cuenta como disponibles los ejemplares en estado `ACTIVO` sin préstamo activo. Para saber cuáles están prestados, Inventario llama a Circulación. Catálogo exige una respuesta por cada ID solicitado, sin duplicados, valores negativos ni IDs ajenos. Un servicio inaccesible o un contrato inválido ocasiona `503`, **no** existencias ficticias de cero.

### 2.3 Préstamos activos y transición de estados

El contrato de Circulación **opera por `ejemplar_id`**, no por `usuario_id`. Un préstamo con `fecha_devolucion IS NULL` es activo, incluso si está vencido.

```http
POST http://ms-circulacion:8000/api/internal/prestamos/activos/consultar/
Content-Type: application/json
X-Internal-Service-Key: <CIRCULACION_INTERNAL_API_KEY>
```

```json
{"ejemplares_ids":[1,2]}
```

```json
{
  "prestamos_activos": [
    {"ejemplar_id":1,"tiene_prestamo_activo":true},
    {"ejemplar_id":2,"tiene_prestamo_activo":false}
  ]
}
```

`POST /api/internal/prestamos/verificar-cambio-estado/` recibe **exactamente un** ID y realiza la comprobación del control de concurrencia de `ControlEjemplar`. Cuando otro préstamo mantiene el bloqueo requerido, Circulación responde `503` con `{"detail":"Registro de préstamo en curso."}`. Inventario rechaza el cambio de estado si existe préstamo activo y no da por libre un ejemplar cuando falla la consulta.

## 3. Autenticación y autorización

- Las rutas internas usan `X-Internal-Service-Key` con la variable propia del **servicio receptor**: `IDENTIDAD_INTERNAL_API_KEY`, `CATALOGO_INTERNAL_API_KEY`, `INVENTARIO_INTERNAL_API_KEY` o `CIRCULACION_INTERNAL_API_KEY`. Las comprobaciones internas exigen una clave de al menos 16 caracteres y rechazan la clave ausente o diferente con `403`.
- Las rutas públicas reciben `Authorization: Bearer <token>`; Identidad valida el token y los servicios aplican permisos por rol. Estudiantes y docentes acceden a catálogo y a sus propias consultas; el bibliotecario administra los recursos habilitados.
- El gateway bloquea `/api/internal/` y `/internal/` con `404`, y elimina `X-Internal-Service-Key` de las solicitudes públicas que reenvía.
- Las claves de MySQL y la clave interna REST tienen propósitos diferentes; ninguna se expone al frontend.

## 4. Límites de espera, validación y errores

| Comunicación | Timeout del cliente HTTP |
|---|---|
| Catálogo → Identidad | `IDENTIDAD_HTTP_TIMEOUT_SECONDS`, valor Compose `3 s` |
| Catálogo → Inventario | `INVENTARIO_HTTP_TIMEOUT_SECONDS`, valor Compose `3 s` |
| Inventario → Identidad, Catálogo o Circulación | Parámetro `*_HTTP_TIMEOUT_SECONDS`, valor Compose `3 s` |
| Circulación → Identidad, Catálogo o Inventario | `3 s` en los clientes REST de Circulación |

Los tiempos anteriores corresponden a clientes internos; el gateway configura aparte tiempos de conexión y lectura del proxy. Códigos principales: `200` para consulta correcta, `400` por entrada inválida, `401` cuando falta o no es válido el Bearer público, `403` por clave interna o rol no autorizado, `404` por recurso individual inexistente o ruta interna bloqueada por Nginx, `405` por método no admitido y `503` por dependencia no disponible. En el flujo de existencias, una respuesta de otro servicio con datos incompletos también se traduce a `503`.

## 5. API pública y consumo desde Angular

`frontend/src/app/core/config/api.config.ts` define `http://localhost:8000/api`. Los siguientes servicios Angular consumen rutas que Nginx dirige a su propietario:

| Funcionalidad Angular | Ruta pública | Campos de respuesta usados |
|---|---|---|
| Catálogo | `GET /api/catalogo/` → Catálogo | `count`, `next`, `previous`, `results`; cada libro incluye autores, categorías y `stock_total`/`stock_disponible` |
| Detalle y filtros | `GET /api/catalogo/{libro_id}/`, `GET /api/catalogo/filtros/` → Catálogo | Datos bibliográficos, existencias; filtros `autores` y `categorias` |
| Ejemplares | `GET/POST /api/ejemplares/`, `GET/PATCH /api/ejemplares/{id}/` → Inventario | Listado paginado, ejemplar físico, estado |
| Mis préstamos | `GET /api/prestamos/mios/` → Circulación | Página de resultados, `resumen` y `estado_cuenta` |
| Mis sanciones | `GET /api/sanciones/mias/` → Circulación | Resultados y `resumen` de sanciones/bloqueos |
| Selección de lectores para préstamos | `GET /api/prestamos/seleccion/usuarios/` → Circulación → Identidad | Búsqueda por `q` y `limite` |

En el catálogo, Angular envía `titulo`, `autor`, `categoria`, `disponible`, `page` y `page_size`. En préstamos propios usa `filtro`, `page` y `page_size`; en sanciones propias, `tipo`, `estado`, `page` y `page_size`. Los servicios Django aceptan estos parámetros y devuelven las estructuras de respuesta correspondientes.

**Pruebas funcionales realizadas desde la interfaz:** sesión de estudiante y docente, catálogo, detalle, filtros, préstamos personales registrados y sanciones registradas. El resultado registrado de esas consultas es correcto para ambos roles. El flujo administrativo del bibliotecario se verificó por separado por el equipo. Estas verificaciones funcionales se distinguen de las pruebas unitarias de cada servicio y de las restricciones REST aplicadas por el backend.

## 6. Comportamiento del cambio de rol en Identidad

El servicio de Identidad aplica una regla adicional cuando `PATCH /api/usuarios/{usuario_id}/` cambia a un usuario existente al rol `bibliotecario`. Su clase `CirculacionPrestamosClient` intenta un `GET` a `CIRCULACION_INTERNAL_URL + "/internal/prestamos/activos/?usuario_id=N"`, esperando un booleano `tiene_prestamos_activos`. Esa ruta **no figura en las URLs que expone actualmente Circulación** y `compose.yaml` no configura `CIRCULACION_INTERNAL_URL` en Identidad. Por ello, con la configuración del repositorio, ese intento responde al cliente público con `503` y no guarda el cambio de rol ni otros campos enviados en la misma operación.

**Esta regla no es el contrato interno por ejemplar** usado por Inventario (`POST /api/internal/prestamos/activos/consultar/`). Se describen ambas conductas como están programadas; no se atribuye a Circulación una ruta que no registra. Las operaciones de iniciar sesión como bibliotecario, registrar usuarios nuevos o cambiar estudiante a docente son flujos diferentes y no requieren esta consulta específica.

## 7. Ubicación de especificaciones detalladas

- Identidad: [`ms_identidad_interna.md`](ms_identidad_interna.md).
- Catálogo: [`ms_catalogo_interna.md`](ms_catalogo_interna.md) y [`ms_catalogo_publica.md`](ms_catalogo_publica.md).
- Inventario: [`ms_inventario_interna.md`](ms_inventario_interna.md).
- Circulación: [`ms_circulacion_interna.md`](ms_circulacion_interna.md).
- Nginx: [`gateway.md`](gateway.md) y `infra/nginx/default.conf`.
- Contratos consumidos desde Angular: [`mis_prestamos.md`](mis_prestamos.md), [`mis_sanciones.md`](mis_sanciones.md), [`libros_ejemplares.md`](libros_ejemplares.md).

## 8. Comprobación reproducible

```bash
docker compose config --quiet
docker compose exec -T api_gateway nginx -t
docker compose exec -T ms-identidad python manage.py test identidad.tests --verbosity 1
docker compose exec -T ms-catalogo python manage.py test catalogo.tests --verbosity 1
docker compose exec -T ms-circulacion python manage.py test circulacion.tests --verbosity 1
docker compose exec -T ms-inventario python manage.py test inventario.tests --verbosity 1
curl -i http://127.0.0.1:8000/api/internal/libros/1/
```

La última petición recibe `404` de Nginx por diseño. Los comandos son reproducibles en un entorno con los contenedores levantados; el resultado de las pruebas funcionales de Angular se consigna en la sección 5.
