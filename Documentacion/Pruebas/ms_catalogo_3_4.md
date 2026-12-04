# Verificación integral del microservicio Catálogo — 3.4 (CATA09)

**Objetivo.** Distinguir entre pruebas locales automatizadas, comportamiento
HTTP real y dependencias entre microservicios. No se marcará como verificada
una integración que solo funcione con mocks. Este procedimiento **no modifica
registros**: todas las llamadas son GET, salvo el POST de consulta (sin escritura)
`/api/internal/libros/resolver/`.

## Matriz de aceptación

| Control | Evidencia | Resultado necesario |
| --- | --- | --- |
| Django y modelos bibliográficos | `python manage.py check`, migraciones y `catalogo.tests` | Sin errores; 93 pruebas existentes aprobadas |
| Configurador del gateway | `scripts/test_configurar_gateway_catalogo.py` | 14 pruebas aprobadas |
| Verificador HTTP de 3.4 | `scripts/test_verificar_catalogo_3_4.py` | 29 pruebas aprobadas |
| Salud del servicio y MySQL | HTTP directo `/health/live/` y `/health/ready/` | 200 y 200 |
| Aislamiento del API Gateway | GET y POST a `/api/internal/` desde Nginx | 404, incluso enviando clave interna |
| Autenticación en rutas públicas | Sin token a `/api/libros/` y `/api/catalogo/` | 401 |
| REST interno de Catálogo | Resolver con clave de Catálogo | 200, IDs cubiertos; sin clave, 403 |
| Identidad real | Token válido de estudiante/docente | 200 en filtros; 403 al intentar administrar |
| Administración con Identidad real | Token válido de bibliotecario | 200 en libros/autores/categorías |
| Catálogo ↔ Inventario | Libros con ejemplares en Inventario | 200, stock coherente, filtro de disponibilidad y detalle |
| Frontend Angular | Pruebas manuales con el navegador | Búsqueda, filtros, paginación y detalle conservan el contrato |

**Estado inicial:** el registro compartido el 28/11/2026 muestra 93/93 pruebas
Django aprobadas, bloqueo de una ruta interna con 404, y 401 sin token en
filtros y libros; además muestra el commit `02ef4b5` enviado a `origin/dev`.
Esto **no certifica** por sí mismo flujos con tokens válidos ni stock real.
Las filas restantes se deben verificar en el entorno de integración y anotar
con su evidencia. Las 29 pruebas del verificador comprueban su propio
funcionamiento con respuestas simuladas; **no** son 29 pruebas entre servicios.

## A. Preparación (Git Bash, raíz del repositorio)

Antes de levantar servicios compartidos, actualizar la rama según el flujo
acordado por el equipo. No reescribir `infra/nginx/default.conf` aquí.

```bash
git status --short
docker compose config --quiet
docker compose ps
docker compose exec -T ms-catalogo python manage.py check
docker compose exec -T ms-catalogo python manage.py showmigrations catalogo
docker compose exec -T ms-catalogo python manage.py test catalogo.tests --verbosity 2
docker compose exec -T ms-catalogo python scripts/test_configurar_gateway_catalogo.py
docker compose exec -T ms-catalogo python scripts/test_verificar_catalogo_3_4.py
docker compose exec -T api_gateway nginx -t
```

La migración `catalogo.0001_inicial_bibliografica` debe aparecer `[X]`.
No ejecutar el comando `seed_catalogo_demo` en una base donde se importará
bibliografía histórica. Evitar pegar claves, tokens o contraseñas en issues.

## B. Pruebas HTTP sin credenciales

El script corre **dentro de `ms-catalogo`**. Por defecto utiliza el gateway
`http://api_gateway:80` y el servicio local `http://127.0.0.1:8000`. Si
Nginx escucha en otro puerto **dentro del contenedor**, usar `--gateway` para
indicar el puerto correcto (el puerto 8000 del host no necesariamente es el
mismo puerto interno de Nginx).

```bash
docker compose exec -T ms-catalogo \
  python scripts/verificar_catalogo_3_4.py
```

Para conservar un informe JSON **sin credenciales** fuera del control de versiones:

```bash
docker compose exec -T ms-catalogo \
  python scripts/verificar_catalogo_3_4.py --json \
  > .git/cata09-verificacion-inicial.json
```

Estados:

- `APROBADO`: resultado HTTP y, cuando corresponda, esquema JSON comprobados.
- `FALLIDO`: error de red, enrutamiento, estado HTTP o contrato inesperado.
- `PENDIENTE`: no se facilitó un token o una dependencia real respondió 503;
  **no debe contarse como prueba superada**.

La ejecución normal devuelve 0 si no hay fallos, aunque haya pendientes;
`--estricto` devuelve 2 si los hay, útil como criterio de cierre o CI.

## C. Pruebas HTTP con tokens reales

Se requieren dos tokens **temporales** emitidos por Identidad, uno de
estudiante/docente y otro de bibliotecario. Escribir **solo el valor del token**,
sin el prefijo `Bearer`. Para impedir que los tokens aparezcan como argumentos
de la línea de comandos, el script permite leerlos por entrada estándar.

```bash
read -r -s -p 'Token estudiante/docente: ' TOKEN_LECTOR; echo
read -r -s -p 'Token bibliotecario: ' TOKEN_BIB; echo
printf '%s\n%s\n' "$TOKEN_LECTOR" "$TOKEN_BIB" | \
  docker compose exec -T ms-catalogo \
  python scripts/verificar_catalogo_3_4.py \
  --lector-stdin --bibliotecario-stdin --json \
  > .git/cata09-verificacion-con-tokens.json
unset TOKEN_LECTOR TOKEN_BIB
```

Si solo se tiene uno de los roles, usar únicamente `--lector-stdin` o
`--bibliotecario-stdin` y suministrar una línea. Los controles sin el otro
rol permanecerán pendientes. **No compartir los archivos `.git`** si se
considera sensible la información del ambiente, aunque el script no guarda
credenciales. Ejecutar `--estricto` para exigir ausencia de pendientes.

Se comprobarán los filtros, el acceso de lectura y la denegación de
administración con rol lector, el acceso a los listados administrativos con
rol bibliotecario, la paginación y las existencias. Si el catálogo no tiene
libros, el chequeo de stock se declara `PENDIENTE`: una página vacía con 200
no prueba que Inventario responda. Asegurar datos de prueba válidos en la
base **antes** de la verificación, sin ejecutar seeds sobre datos históricos.

## D. Dependencia externa y pruebas manuales

La respuesta HTTP 503 para consultas que requieren stock indica que falta
verificar el contrato con Inventario; **no** debe reemplazarse por un 0
inventado. El contrato definitivo es:

`POST http://ms-inventario:8000/api/internal/existencias/consultar/`

Solicitud: `{"libros_ids": [1, 2]}`. Respuesta: `{"existencias":
[{"libro_id":1,"stock_total":3,"stock_disponible":2},
{"libro_id":2,"stock_total":0,"stock_disponible":0}]}`. Los IDs y valores son
ilustrativos. La configuración objetivo requiere
`INVENTARIO_INTERNAL_API_KEY`, acordada con el equipo propietario del
endpoint, y red Docker compartida. La implementación actual de Catálogo aún
apunta a Circulación, por lo que esta prueba queda pendiente hasta migrar ese
cliente.

Para comprobar Angular manualmente, ingresar con una cuenta autorizada,
abrir el catálogo y verificar búsqueda por título, autor o ISBN; filtros por
autor/categoría; paginación; solo disponibles; detalle; y administración con
bibliotecario. Capturar las solicitudes y estados desde el navegador, pero
**ocultar valores de `Authorization`, cookies y claves internas** en las
capturas. No modificar Angular para ocultar fallas del backend.

## E. Diagnóstico y cierre

- `/health/ready/` ≠ 200: revisar `db-catalogo`, migraciones y conectividad MySQL.
- Filtros con Bearer = 503: revisar `ms-identidad`, clave interna y contrato de validación.
- Filtros = 200 pero listado de libros = 503: revisar el proveedor de existencias configurado, la API interna y su clave.
- Gateway devuelve 404 en `/api/catalogo/`: revisar rutas de Nginx y `nginx -t`.
- Gateway devuelve 200 en `/api/internal/*`: vulnerabilidad; no cerrar el issue.
- Datos de stock incompletos o contradictorios: error; no dar por correcta la integración.

**Criterio para cerrar 3.4:** evidencias de pruebas locales aprobadas,
verificaciones HTTP sin fallos, y pruebas reales con Identidad e Inventario
aprobadas; además, verificación manual del frontend. Si otro microservicio
no está disponible, registrar la dependencia como **pendiente** y coordinar
una verificación posterior en el issue de integración. No declarar 3.4
completamente integrado por el solo hecho de aprobar las pruebas con mocks.
