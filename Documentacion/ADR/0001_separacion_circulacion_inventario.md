# ADR 0001: Separación de Circulación e Inventario en cuatro microservicios independientes

- **Estado:** Aceptada por el equipo
- **Rama de referencia:** `dev` (`7129486`)

---

## 1. Contexto

Durante la descomposición del sistema monolítico BiblioTech hacia una arquitectura de microservicios con Django REST Framework y bases de datos MySQL 8.4 independientes, el diseño inicial contemplaba tres servicios (`Identidad`, `Catálogo` y `Circulación e Inventario`). Sin embargo, durante la implementación en paralelo de los módulos de negocio, Circulación e Inventario se desarrollaron como dos servicios separados (`ms-circulacion` y `ms-inventario`), cada uno con su propia base de datos, contenedor y contratos REST.

El equipo decidió conservar esta separación como arquitectura definitiva del proyecto.

---

## 2. Arquitectura original de tres microservicios

El documento de diseño inicial (`BiblioTech_1.2_Arquitectura_y_distribucion_de_datos.docx`) proponía:
1. **Identidad y Usuarios** (`db_identidad`): `Usuario`, `Rol`, `TokenAcceso`.
2. **Catálogo Bibliográfico** (`db_catalogo`): `Libro`, `Autor`, `Categoria`, `LibroAutor`, `CategoriaLibro`.
3. **Circulación e Inventario** (`db_circulacion`): `Ejemplar`, `Prestamo`, `Sancion` en una misma base relacional con claves foráneas locales entre copias físicas y préstamos.

---

## 3. Decisión de separar Circulación e Inventario

Conservar oficialmente la separación de `ms-circulacion` y `ms-inventario`, adoptando una **arquitectura definitiva de cuatro microservicios independientes**, con cuatro bases de datos MySQL aisladas y comunicación exclusiva mediante contratos HTTP REST internos protegidos con `X-Internal-Service-Key`.

---

## 4. Arquitectura definitiva de cuatro microservicios

| Microservicio | Base de datos | Red de datos | Puerto local | Entidades propias |
|---|---|---|---|---|
| `ms-identidad` | `db_identidad` | `datos_identidad` | `18081` | `Usuario`, `Rol`, `TokenAcceso` |
| `ms-catalogo` | `db_catalogo` | `datos_catalogo` | `18082` | `Libro`, `Autor`, `Categoria`, `LibroAutor`, `CategoriaLibro` |
| `ms-circulacion` | `db_circulacion` | `datos_circulacion` | `18083` | `Prestamo`, `Sancion`, `ControlLector`, `ControlEjemplar` |
| `ms-inventario` | `db_inventario` | `datos_inventario` | `18084` | `Ejemplar` |

Entrada pública única mediante `api_gateway` (Nginx en puerto `8000`) para `frontend` (Angular en puerto `4200`).

---

## 5. Alternativas consideradas

1. **Mantener cuatro microservicios independientes (opción aceptada):** preserva los límites ya implementados, evita reescribir modelos, migraciones y repositorios en ejecución y mantiene la autonomía de desarrollo entre integrantes.
2. **Fusionar Inventario dentro de Circulación (opción descartada):** requeriría trasladar `Ejemplar`, migraciones, pruebas, endpoints públicos/internos y datos de `db_inventario` hacia `ms-circulacion` y `db_circulacion`, rompiendo el avance paralelo ya probado.

---

## 6. Justificación

La decisión se sustenta en tres criterios arquitectónicos:
- **Separación de responsabilidades:** Inventario administra el ciclo de vida físico de las copias (`Ejemplar`, códigos únicos, estados `ACTIVO`/`MANTENIMIENTO`/`BAJA` y existencias), mientras Circulación gestiona el ciclo operativo de uso (`Prestamo`, devoluciones, multas, bloqueos y pagos).
- **Cohesión funcional:** cada servicio agrupa únicamente casos de uso, validadores y reglas de negocio pertenecientes a su subdominio.
- **Independencia de persistencia:** cada microservicio es dueño exclusivo de su esquema, migraciones y credenciales en MySQL, sin llaves foráneas ni consultas SQL entre bases distintas.

---

## 7. Consecuencias positivas

- **Demostradas en el código actual:**
  - Desarrollo, migraciones y pruebas automatizadas independientes (`95/95` pruebas en `ms-inventario`, pruebas unitarias y de servicios en `ms-circulacion`, `ms-catalogo` y `ms-identidad`).
  - Contratos REST internos explícitos entre Inventario, Circulación, Catálogo e Identidad.
  - Aislamiento de fallos mediante respuestas `HTTP 503` cuando una dependencia remota no responde.
- **Esperadas a nivel arquitectónico:**
  - Mantenibilidad modular al evolucionar reglas de inventario físico sin acoplamiento ORM con reglas de préstamos o sanciones.
  - Posibilidad de desplegar o ajustar cada servicio por separado sin alterar el esquema de los demás.

---

## 8. Costos y compromisos técnicos

- Mayor complejidad de infraestructura (cuatro servicios Django, cuatro instancias/bases MySQL, cuatro redes internas y más variables en `.env` y `compose.yaml`).
- Sobrecarga de latencia y serialización JSON por llamadas REST internas en operaciones que antes eran consultas ORM locales.
- Mayor superficie de configuración que requiere sincronización estricta de claves internas (`*_INTERNAL_API_KEY`) y migraciones entre entornos de los integrantes.

---

## 9. Retos de consistencia distribuida

- **Ausencia de transacciones ACID entre `db_inventario` y `db_circulacion`:** `transaction.atomic()` y `select_for_update()` en un servicio no bloquean filas en el otro.
- **Mecanismo implementado actualmente en `dev`:**
  - `ms-circulacion` (`registrar_prestamo`) adquiere bloqueos locales sobre `ControlLector` y `ControlEjemplar` (`select_for_update().get_or_create`), consulta `GET /api/internal/ejemplares/{id}/ficha/?bloquear=1` en `ms-inventario` (lectura bloqueante puntual que espera cualquier `PATCH` en curso y se libera al terminar el HTTP GET) e inserta `Prestamo` protegido por `UNIQUE(ejemplar_activo_id)`.
  - `ms-inventario` (`EjemplarService.cambiar_estado`) bloquea `Ejemplar` (`select_for_update()`) y llama a `POST /api/internal/prestamos/verificar-cambio-estado/` en `ms-circulacion`, que ejecuta `ControlEjemplar.objects.select_for_update(nowait=True).filter(pk=ids[0])` (evitando esperas circulares/deadlocks al responder `503` ante colisión `ER_LOCK_NOWAIT`).
- **Limitaciones pendientes de verificación:** si aún no existe fila en `ControlEjemplar` para el ejemplar, `filter(pk=ids[0])` en `verificar-cambio-estado/` no adquiere bloqueo de fila; además, la coordinación entre ambos servicios requiere pruebas multihilo reales en ejecución antes de dar la concurrencia por certificada.
- **Fallo parcial en operaciones compuestas:** si `POST /api/prestamos/{id}/devolucion/` confirma la devolución en `db_circulacion` pero falla la lectura de estado en `ms-inventario`, Circulación devuelve `HTTP 503` (`DEVOLUCION_REGISTRADA_ESTADO_NO_DISPONIBLE`) y permite recuperar el comprobante vía `GET /api/prestamos/{id}/devolucion/`.

---

## 10. Impacto sobre la documentación y los contratos REST

- La documentación vigente debe reflejar cuatro microservicios, cuatro bases de datos y los puertos `18081`–`18084`.
- Los contratos internos de Inventario (`GET /api/internal/ejemplares/{id}/`, `GET /api/internal/ejemplares/{id}/ficha/`, `POST /api/internal/ejemplares/resolver/`, `POST /api/internal/existencias/consultar/`) y los de Circulación (`POST /api/internal/prestamos/activos/consultar/`, `POST /api/internal/prestamos/verificar-cambio-estado/`) deben documentarse en sus respectivos servicios.
- Los documentos históricos del monolito y del diseño inicial de tres microservicios se conservan como antecedente.

---

## 11. Estado real de las integraciones

- **Operativas en código (`dev`):**
  - `ms-inventario` ↔ `ms-identidad` (validación de tokens Bearer).
  - `ms-inventario` ↔ `ms-catalogo` (validación y resolución de libros).
  - `ms-inventario` ↔ `ms-circulacion` (consulta de préstamos activos y disponibilidad/ficha/resolución de ejemplares).
  - `ms-circulacion` ↔ `ms-identidad` (tokens, lectores y elegibilidad).
  - `api_gateway` enruta rutas públicas de los cuatro microservicios (`auth`/`usuarios`/`roles`, `libros`/`autores`/`categorias`/`catalogo`, `ejemplares`, `prestamos`/`devoluciones`/`sanciones`).
- **Pendientes en código:**
  - `ms-catalogo` (`config/settings.py` y `compose.yaml`) continúa configurando `CIRCULACION_INTERNAL_BASE_URL=http://ms-circulacion:8000` para consultar existencias, en lugar de apuntar a `ms-inventario`.
  - Validación integral de concurrencia distribuida entre préstamos y cambios de estado físico en entorno conjunto.
