# BiblioTech — Sistema de gestión de biblioteca

Proyecto académico de **Arquitectura de Software** para la gestión de usuarios, catálogo bibliográfico y circulación de ejemplares. El sistema original se desarrolló con Angular, Django REST Framework y MySQL; la rama `dev` implementa una **arquitectura de cuatro microservicios con bases de datos independientes y comunicación REST**.

> **Arquitectura definitiva (4 microservicios):** BiblioTech opera con **cuatro microservicios independientes** (`ms-identidad`, `ms-catalogo`, `ms-circulacion` y `ms-inventario`), cada uno con su propia base de datos MySQL 8.4 (`db_identidad`, `db_catalogo`, `db_circulacion`, `db_inventario`), expuestos tras el API Gateway Nginx (`http://localhost:8000`) para Angular (`http://localhost:4200`). Ver decisión formal en [ADR 0001](../ADR/0001_separacion_circulacion_inventario.md).

## 1. Alcance y estado de implementación

| Componente | Estado en `dev` | Base / Red | Responsabilidad |
|---|---|---|---|
| `ms-identidad` | **Implementado** | `db_identidad` / `datos_identidad` | Usuarios, roles, autenticación, autorización, sesiones, tokens y búsqueda de lectores |
| `ms-catalogo` | **Implementado** | `db_catalogo` / `datos_catalogo` | Libros, autores, categorías, información bibliográfica y catálogo público |
| `ms-circulacion` | **Implementado** | `db_circulacion` / `datos_circulacion` | Préstamos, elegibilidad, devoluciones, sanciones, pagos, bloqueos e historiales |
| `ms-inventario` | **Implementado** | `db_inventario` / `datos_inventario` | Ejemplares físicos (`Ejemplar`), códigos únicos, estados físicos, disponibilidad y cálculo de existencias |
| `api_gateway` | **Operativo** | Red `api` | Entrada pública Nginx (`8000`), reenvío Bearer, CORS y bloqueo `/api/internal/` (`404`) |
| `frontend` | **Operativo** | Red `api` | Interfaz Angular (`4200`) |

**Integración operativa:** `ms-catalogo` consulta existencias por lote a `ms-inventario`; Inventario calcula la disponibilidad con préstamos activos de Circulación.

## 2. Arquitectura y persistencia

```mermaid
flowchart LR
    UI["Angular (4200)"] -->|HTTP JSON Bearer| GW["Nginx API Gateway (8000)"]
    GW -->|"/api/auth/, /api/usuarios/, /api/roles/"| ID["ms-identidad (18081)"]
    GW -->|"/api/libros/, /api/autores/, /api/categorias/, /api/catalogo/"| CAT["ms-catalogo (18082)"]
    GW -->|"/api/prestamos/, /api/devoluciones/, /api/sanciones/"| CIRC["ms-circulacion (18083)"]
    GW -->|"/api/ejemplares/"| INV["ms-inventario (18084)"]

    ID --> DBID[("db_identidad")]
    CAT --> DBCAT[("db_catalogo")]
    CIRC --> DBCIRC[("db_circulacion")]
    INV --> DBINV[("db_inventario")]

    INV -.->|"REST: libros"| CAT
    INV -.->|"REST: tokens"| ID
    INV -.->|"REST: préstamos activos"| CIRC
    CIRC -.->|"REST: disponibilidad, ficha y resolver"| INV
    CIRC -.->|"REST: tokens y lectores"| ID
    CAT -.->|"REST: tokens"| ID
    CAT -.->|"REST: existencias por libro"| INV
```

```mermaid
erDiagram
    DB_IDENTIDAD_Usuario ||--o{ DB_IDENTIDAD_TokenAcceso : "local"
    DB_IDENTIDAD_Rol ||--o{ DB_IDENTIDAD_Usuario : "local"
    DB_CATALOGO_Libro ||--o{ DB_CATALOGO_LibroAutor : "local"
    DB_CATALOGO_Autor ||--o{ DB_CATALOGO_LibroAutor : "local"
    DB_CATALOGO_Libro ||--o{ DB_CATALOGO_CategoriaLibro : "local"
    DB_CATALOGO_Categoria ||--o{ DB_CATALOGO_CategoriaLibro : "local"
    DB_CIRCULACION_Prestamo ||--o{ DB_CIRCULACION_Sancion : "local"
```

> Las relaciones entre microservicios (`Ejemplar.libro_id` → `Libro`, `Prestamo.ejemplar_id` → `Ejemplar`, `Prestamo.usuario_id` → `Usuario`) son **referencias lógicas por ID**, nunca claves foráneas físicas entre bases independientes.

El código del **monolito de referencia** permanece en `backend/biblioteca/`, pero **no se ejecuta en el `compose.yaml` actual**. Las redes internas `datos_identidad`, `datos_catalogo`, `datos_circulacion` y `datos_inventario` aíslan cada MySQL; los cuatro servicios y Nginx se comunican por la red `api`.

## 3. Tecnologías

| Área | Tecnología en el repositorio |
|---|---|
| Frontend | Angular 21.2, TypeScript 5.9, Node.js 24 |
| Microservicio | Python 3.12, Django 5.2, Django REST Framework 3.16 |
| Persistencia | MySQL 8.4 y `mysqlclient` |
| Gateway | Nginx 1.28 Alpine |
| Infraestructura | Docker y Docker Compose v2 |
| Pruebas | Django Test Runner, pruebas HTTP con Python y Postman; pruebas Angular mediante el proyecto frontend |

Las dependencias de Identidad se declaran en `backend/ms-identidad/requirements.txt`; las del frontend, en `frontend/package.json` y `frontend/package-lock.json`.

## 4. Organización del repositorio

```text
BiblioTech-Microservicios/
├── compose.yaml
├── .env.example
├── backend/
│   ├── ms-identidad/          # Microservicio de identidad y usuarios
│   ├── ms-catalogo/           # Microservicio de catálogo bibliográfico
│   ├── ms-circulacion/        # Microservicio de préstamos, devoluciones y sanciones
│   ├── ms-inventario/         # Microservicio de ejemplares físicos y existencias
│   │   ├── config/
│   │   ├── identidad/
│   │   ├── scripts/verificar_gateway.py
│   │   ├── Dockerfile
│   │   └── requirements.txt
│   └── biblioteca/            # Código heredado del monolito; referencia
├── frontend/                  # Angular original
├── infra/nginx/default.conf   # Enrutamiento y seguridad del gateway
└── Documentacion/
    ├── API/                    # Contratos externos, internos y gateway
    ├── Postman/                # Colección unificada de Identidad
    └── ...                     # Diagramas, prototipos y reglas de negocio
```

## 5. Requisitos y puertos

Se necesita **Git**, **Docker Desktop** (o Docker Engine con Compose v2) y acceso a Internet para construir o descargar imágenes. No hace falta instalar Python, MySQL o Angular CLI en el equipo si se trabaja mediante contenedores.

| Recurso | URL o puerto local | Observación |
|---|---|---|
| Frontend Angular | `http://localhost:4200/` | Servidor Angular de desarrollo |
| Login | `http://localhost:4200/login` | Entrada de los tres perfiles |
| API Gateway | `http://localhost:8000/` | Entrada pública del backend |
| API pública de Identidad | `http://localhost:8000/api/` | Requiere ruta concreta |
| Health de Identidad | `http://localhost:8000/health/ready/` | Responde `200` si MySQL está disponible |
| Identidad directa | `http://localhost:18081/` | Solo `127.0.0.1`, para depuración local de `ms-identidad` |
| Catálogo directo | `http://localhost:18082/` | Solo `127.0.0.1`, para depuración local de `ms-catalogo` |
| Circulación directa | `http://localhost:18083/` | Solo `127.0.0.1`, para depuración local de `ms-circulacion` |
| Inventario directo | `http://localhost:18084/` | Solo `127.0.0.1`, para depuración local de `ms-inventario` |
| Bases MySQL (`db_*`) | Puerto `3306` **solo dentro de Docker** | No se publican en el equipo anfitrión |

Los puertos locales **4200, 8000, 18081, 18082, 18083 y 18084** deben estar disponibles. La raíz `/api/` no es una página web y puede devolver `404`; utiliza un endpoint específico.

## 6. Instalación desde cero (rama `dev`)

Todos los comandos siguientes se ejecutan desde la **raíz del repositorio**, donde está `compose.yaml`.

### 6.1 Clonar la rama

```bash
git clone --branch dev https://github.com/Kaltum-Viveros/BiblioTech-Microservicios.git
cd BiblioTech-Microservicios
```

### 6.2 Preparar variables locales

En **PowerShell**:

```powershell
Copy-Item .env.example .env
```

En **Git Bash** o Linux:

```bash
cp .env.example .env
```

Edita `.env` para configurar **todas** las variables ya previstas. El archivo
`.env.example` es la fuente completa; el bloque siguiente solo ilustra las de
Identidad:

```dotenv
# Identidad — valores ilustrativos de desarrollo (sustituir localmente)
IDENTIDAD_DB_NAME=db_identidad
IDENTIDAD_DB_USER=identidad_app
IDENTIDAD_DB_PASSWORD=CAMBIAR_CLAVE_MYSQL_APP
IDENTIDAD_DB_ROOT_PASSWORD=CAMBIAR_CLAVE_MYSQL_ROOT
IDENTIDAD_DJANGO_SECRET_KEY=CAMBIAR_SECRETO_DJANGO
IDENTIDAD_INTERNAL_API_KEY=CAMBIAR_CLAVE_SERVICIO_INTERNA
AUTH_TOKEN_TTL_HOURS=8
DJANGO_TIME_ZONE=America/Mexico_City
```

Se pueden utilizar valores **fijos** para desarrollo; no es necesario regenerarlos al iniciar. La clave de servicio debe cumplir la validación mínima configurada en Identidad (**16 caracteres** en el entorno de desarrollo). **No publiques `.env`**, contraseñas ni tokens: son credenciales aunque el entorno sea académico.

> Cambiar las variables de contraseña de MySQL **no modifica automáticamente** las credenciales de un volumen que ya fue inicializado. Si tienes datos existentes, consérvalos y actualiza la configuración de forma compatible; no borres el volumen para resolver un problema de conexión.

### 6.3 Construir y levantar los servicios

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Los servicios definidos son `db-identidad`, `ms-identidad`, `db-catalogo`,
`ms-catalogo`, `db-circulacion`, `ms-circulacion`, `db-inventario`,
`ms-inventario`, `api_gateway` y `frontend`. Cada base y microservicio
incluye comprobaciones de salud; Angular puede requerir tiempo para compilar.

### 6.4 Aplicar migraciones de los cuatro microservicios

```powershell
docker compose exec ms-identidad python manage.py migrate
docker compose exec ms-catalogo python manage.py migrate
docker compose exec ms-circulacion python manage.py migrate
docker compose exec ms-inventario python manage.py migrate
```

Cada migración pertenece únicamente a la base de datos de su servicio y no
requiere ejecutar el monolito. Para consultar el esquema aplicado:

```powershell
docker compose exec ms-identidad python manage.py showmigrations identidad
docker compose exec ms-catalogo python manage.py showmigrations catalogo
docker compose exec ms-circulacion python manage.py showmigrations circulacion
docker compose exec ms-inventario python manage.py showmigrations inventario
```

### 6.5 Cargar usuarios y roles de demostración

El seed requiere la variable `IDENTIDAD_SEED_PASSWORD` (al menos 12 caracteres). Se puede proporcionar solo a la ejecución del comando:

```powershell
docker compose exec -e "IDENTIDAD_SEED_PASSWORD=Biblioteca123*" ms-identidad python manage.py seed_identidad_demo
```

Cuentas de demostración:

| Correo | Rol |
|---|---|
| `esme@bibliotech.com` | Estudiante |
| `saul@bibliotech.com` | Docente |
| `kalt@bibliotech.com` | Bibliotecario |

Para una instalación nueva, las tres cuentas reciben la contraseña indicada al ejecutar el seed. Si las cuentas ya existían, el seed **no sustituye sus contraseñas** por defecto. Para restablecerlas explícitamente:

```powershell
docker compose exec -e "IDENTIDAD_SEED_PASSWORD=Biblioteca123*" ms-identidad python manage.py seed_identidad_demo --reset-passwords
```

**Atención:** `--reset-passwords` revoca los tokens activos de esas cuentas; úsalo solamente cuando sea necesario.

### 6.6 Comprobar disponibilidad

```powershell
docker compose ps
curl.exe -i http://localhost:8000/health/live/
curl.exe -i http://localhost:8000/health/ready/
curl.exe -I http://localhost:4200/
```

Cuando el frontend esté disponible, abre `http://localhost:4200/login`. Si el navegador muestra `ERR_CONNECTION_REFUSED`, verifica primero que el contenedor `frontend` esté en ejecución y revisa sus logs; no es necesariamente un problema de la API.

## 7. API pública del microservicio de Identidad

El frontend consume las siguientes rutas a través del gateway (`http://localhost:8000`):

| Método | Ruta | Acceso |
|---|---|---|
| `POST` | `/api/auth/login/` | Público; credenciales válidas |
| `POST` | `/api/auth/logout/` | Bearer |
| `GET` | `/api/auth/me/` | Bearer |
| `GET` | `/api/auth/access/lector/` | Estudiante o docente |
| `GET` | `/api/auth/access/bibliotecario/` | Bibliotecario |
| `GET` | `/api/usuarios/` | Bibliotecario; paginación |
| `POST` | `/api/usuarios/` | Bibliotecario |
| `GET` | `/api/usuarios/{usuario_id}/` | Bibliotecario |
| `PATCH` | `/api/usuarios/{usuario_id}/` | Bibliotecario |
| `GET` | `/api/roles/` | Bibliotecario |
| `GET` | `/health/live/` | Público |
| `GET` | `/health/ready/` | Público |

La autenticación utiliza **tokens Bearer opacos** que se almacenan mediante hash SHA-256 en Identidad. Las contraseñas se almacenan mediante el sistema de hashing de Django. La autorización se verifica en el backend, no solo mediante los guards de Angular.

Ejemplo de login:

```http
POST http://localhost:8000/api/auth/login/
Content-Type: application/json
```

```json
{
  "email": "esme@bibliotech.com",
  "password": "<contrasena_del_seed>"
}
```

El contrato completo de campos, códigos y reglas de negocio está en [API externa de Identidad](ms_identidad_externa.md).

## 8. API interna y comunicación REST

Los microservicios consumidores que necesiten verificar un token o consultar
usuarios utilizan la dirección interna de Docker:

`http://ms-identidad:8000/api/internal/`

| Método | Ruta | Función |
|---|---|---|
| `POST` | `/api/internal/auth/validar/` | Validar un token opaco y devolver usuario y rol |
| `GET` | `/api/internal/usuarios/{usuario_id}/` | Consultar identidad por ID |
| `POST` | `/api/internal/usuarios/resolver/` | Resolver hasta 100 IDs por solicitud |

Todas estas operaciones requieren la cabecera `X-Internal-Service-Key`, distinta del Bearer del usuario. El consumidor debe comprobar `valido: true` y el rol antes de autorizar una operación. **Nginx rechaza públicamente `/api/internal/`**; en desarrollo puede probarse directamente desde `http://localhost:18081`.

Consulta [API interna de Identidad](ms_identidad_interna.md) y [API Gateway](gateway.md).

## 9. Compatibilidad con Angular y limitaciones actuales

El frontend original permanece sin cambios y su `API_BASE_URL` sigue apuntando a `http://localhost:8000/api`. Las rutas y estructuras de login, sesión, roles y usuarios se conservaron para permitir su funcionamiento sin reescribir los servicios Angular.

**Disponible para comprobar:** login por los tres perfiles, restauración y cierre de sesión, navegación por rol, listado/registro/edición de usuarios y consulta de roles.

**Disponible en los microservicios:** Catálogo, Inventario y Circulación ya
exponen sus rutas de negocio mediante el Gateway. Catálogo consulta las
existencias a Inventario; una indisponibilidad o respuesta inconsistente de
esa dependencia se traduce en `503`, sin autorizar al frontend a conectarse
al monolito.

## 10. Pruebas y verificación

### 10.1 Suite Django de Identidad

```powershell
docker compose exec ms-identidad python manage.py check
docker compose exec ms-identidad python manage.py makemigrations --check --dry-run identidad
docker compose exec ms-identidad python manage.py test identidad.tests -v 2
```

**Última ejecución compartida durante la etapa C07:** **86 pruebas aprobadas**. Estas pruebas incluyen modelos, seed, autenticación, permisos, usuarios, contratos internos y salud del servicio. Django crea y destruye una base temporal `test_db_identidad`.

Si MySQL impide crear esa base temporal, revisa los permisos del usuario `identidad_app` sobre `test_db_identidad`; no reemplaces la base de aplicación ni elimines el volumen persistente.

### 10.2 Integración HTTP del gateway

```powershell
docker compose exec api_gateway nginx -t
docker compose exec -e "GATEWAY_TEST_PASSWORD=Biblioteca123*" ms-identidad python scripts/verificar_gateway.py
```

**Última ejecución compartida durante la etapa C07:** **19 pruebas HTTP aprobadas**. Validan enrutamiento, autenticación por rol, CORS, rechazo de rutas internas, errores esperados y revocación de sesiones.

### 10.3 Colección única Postman de Identidad

Importa [BiblioTech_MS_Identidad.postman_collection.json](../Postman/BiblioTech_MS_Identidad.postman_collection.json). Contiene **82 peticiones** para la API externa, la API interna y las comprobaciones del gateway, con casos de éxito y error intencional.

Configura las variables `password_demo`, `password_nuevo` y `internal_key` en Postman; no deben almacenarse en el archivo versionado. Ejecuta la colección en orden con una sola iteración. La colección permite validar las respuestas públicas de Identidad mediante solicitudes HTTP reproducibles.

### 10.4 Comprobaciones del frontend

```powershell
docker compose up -d --build frontend
docker compose ps -a
docker compose logs --tail=100 frontend
docker compose exec frontend npm run build
```

Comprueba visualmente el login, el perfil mostrado, los permisos, el listado, registro y edición de usuarios y el logout. La validación visual complementa las pruebas Django y las verificaciones del gateway; las consultas personales, el catálogo y sus filtros también se han recorrido desde Angular con usuarios estudiante y docente.

## 11. Operación y diagnóstico

```powershell
# Arrancar todos los servicios
docker compose up -d

# Estado de contenedores
docker compose ps -a

# Logs de infraestructura y frontend
docker compose logs --tail=100 db-identidad ms-identidad db-catalogo ms-catalogo db-circulacion ms-circulacion db-inventario ms-inventario api_gateway frontend

# Comprobación de Nginx
docker compose exec api_gateway nginx -t

# Reiniciar únicamente Angular
docker compose restart frontend

# Detener sin borrar los datos de MySQL
docker compose down
```

| Síntoma | Qué verificar |
|---|---|
| `localhost:4200` rechaza la conexión | `docker compose ps -a` y `docker compose logs frontend`; levantar `frontend` |
| Angular abre pero no inicia sesión | `health/ready/`, seed, contraseña usada, respuesta de `/api/auth/login/` |
| Catálogo muestra `503` al solicitar stock | Estado de Inventario, clave interna y respuesta del contrato de existencias |
| Una ruta pública responde `503` | Estado del microservicio propietario, logs del gateway y dependencia consultada |
| Cambiar lector a bibliotecario responde `503` | Verificar el contrato de préstamos activos y la configuración entre Identidad y Circulación |
| Fallo de autenticación tras resetear el seed | El reset revoca sesiones; iniciar sesión nuevamente |
| Error de creación de `test_db_identidad` | Privilegios MySQL para la base temporal de pruebas |
| Problemas de Docker por OneDrive | Considerar clonar en una carpeta local no sincronizada |

**No uses `docker compose down -v`** si necesitas conservar `db_identidad`; esa opción elimina también el volumen persistente.

## 12. Trazabilidad de requisitos y reglas de negocio

| Requisito | Reglas relacionadas | Microservicio(s) responsable(s) |
|---|---|---|
| **RF1** Gestión de ejemplares | RN-01 a RN-05, RN-08, RN-19, RN-20 | `ms-catalogo` (RN-01, RN-19), `ms-inventario` (RN-02 a RN-05), `ms-circulacion` (RN-04 consulta préstamo activo), `ms-identidad` (RN-08 roles) |
| **RF2** Usuarios y roles | RN-07, RN-08, RN-20 | `ms-identidad` (coordinado con `ms-circulacion` si cambia rol con préstamos activos) |
| **RF3** Préstamos | RN-02 a RN-05, RN-09 a RN-12, RN-20 | `ms-circulacion` (RN-09 a RN-12), `ms-inventario` (RN-02 a RN-05 disponibilidad/estado), `ms-identidad` (rol/lector) |
| **RF4** Devoluciones y sanciones | RN-10, RN-13 a RN-18, RN-20 | `ms-circulacion` (lectura opcional de estado en `ms-inventario` al devolver) |
| **RF5** Consulta del catálogo | RN-01, RN-06, RN-19 | `ms-catalogo` (fichas y filtros) + `ms-inventario` (stock total/disponible) |

## 13. Documentación del proyecto

**Contratos REST (issue 1.3, #4):** [Comunicaciones internas entre Identidad, Catálogo, Inventario y Circulación y su consumo desde Angular](contratos_rest_1_3.md).

- [Decisión arquitectónica ADR 0001 (4 microservicios)](../ADR/0001_separacion_circulacion_inventario.md).
- [API externa de Identidad](ms_identidad_externa.md) y [API interna de Identidad](ms_identidad_interna.md).
- [API pública de Catálogo](ms_catalogo_publica.md), [interna](ms_catalogo_interna.md), [gateway](ms_catalogo_gateway.md) y [existencias](../API_catalogo.md).
- [API interna de Inventario](ms_inventario_interna.md) y [API interna de Circulación](ms_circulacion_interna.md).
- [Contrato del API Gateway](gateway.md).
- Contratos funcionales originales: [libros y ejemplares](libros_ejemplares.md), [préstamos](prestamos.md), [devoluciones](devoluciones.md), [sanciones](sanciones.md), [mis préstamos](mis_prestamos.md), [mis sanciones](mis_sanciones.md).
- Antecedentes históricos: [Reglas de negocio (PDF)](../Reglas_de_negocio_Biblioteca.docx%20.pdf), [documentación de diseño inicial](../Documentacion%20microservicios/), [diagramas en capas](../diagramas%20arq%20en%20capas/), [diagramas de flujo](../DiagramasDeFlujo/), [navegación](../DiagramasDeNavegacion/) y [prototipos UI](../PrototipoUI/).

## 13. Alcance del despliegue

El Compose actual está orientado a **desarrollo y demostración académica**: utiliza el servidor de desarrollo de Django, `ng serve`, `DJANGO_DEBUG=1` y credenciales locales. No representa un despliegue de producción. Antes de exponerlo públicamente serían necesarios servidores de producción, HTTPS, gestión segura y rotación de secretos, controles de red, respaldos y políticas de observabilidad.

**Estado de cierre de Identidad:** backend y gateway implementados, con **86 pruebas Django y 19 pruebas HTTP del gateway aprobadas** en las ejecuciones compartidas. La aceptación visual del frontend y la ejecución total de Postman deben registrarse por separado antes de afirmar que el ciclo integral de pruebas está completo.
