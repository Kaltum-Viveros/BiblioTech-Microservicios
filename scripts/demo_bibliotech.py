import argparse
import json
import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from demo_datos import BIBLIOTECARIO, DOCENTE, ESTUDIANTE, crear_plan


RAIZ = Path(__file__).resolve().parents[1]
SERVICIOS = ("catalogo", "inventario", "circulacion")
COMPOSE = ("docker", "compose", "-p", "bibliotech-microservicios")
FUENTE = Path(__file__).with_name("demo_servicio.py").read_text(encoding="utf-8")
HTTP = build_opener(ProxyHandler({}))


def ejecutar(*comando, entrada=None):
    proceso = subprocess.run(
        comando, cwd=RAIZ, input=entrada, capture_output=True,
        encoding="utf-8", errors="replace", timeout=90,
    )
    if proceso.returncode:
        # No imprimir argumentos, respuestas o trazas de servicios con credenciales.
        detalle = proceso.stderr.strip().splitlines()
        ultima = detalle[-1] if detalle else "sin detalle"
        if "Error:" not in ultima or any(x in ultima.lower() for x in ("password", "token", "secret", "access denied", "clave")):
            ultima = "consulta las comprobaciones y registros locales del servicio"
        raise RuntimeError(f"Falló {comando[0]} (código {proceso.returncode}): {ultima}")
    return proceso.stdout


def compose(*args, entrada=None):
    return ejecutar(*COMPOSE, *args, entrada=entrada)


def servicio(nombre, modo, datos=None):
    salida = compose(
        "exec", "-T", f"ms-{nombre}", "python", "manage.py",
        "shell", "--no-imports", "-c", FUENTE,
        entrada=json.dumps({"servicio": nombre, "modo": modo, "datos": datos}),
    )
    return json.loads(salida.strip().splitlines()[-1])


def comprobar_entorno():
    contexto = ejecutar("docker", "context", "show").strip()
    info = json.loads(ejecutar("docker", "context", "inspect", contexto))[0]
    host = info["Endpoints"]["docker"]["Host"]
    if os.environ.get("DOCKER_HOST") or not host.startswith("npipe://"):
        raise RuntimeError("Se requiere el Docker Desktop local de Windows y DOCKER_HOST sin configurar")
    puerta = compose("ps", "-a", "-q", "api_gateway").strip()
    if not puerta:
        raise RuntimeError("No existe api_gateway en el proyecto esperado")
    directorio = ejecutar(
        "docker", "inspect", "--format", '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}', puerta,
    ).strip()
    if Path(directorio).resolve() != RAIZ:
        raise RuntimeError("El stack Docker no corresponde a este checkout")
    if ejecutar("git", "branch", "--show-current").strip() != "dev":
        raise RuntimeError("La carga de demostración requiere la rama dev")


def snapshots():
    return {nombre: servicio(nombre, "snapshot") for nombre in SERVICIOS}


def validar_estructura(datos):
    for nombre in SERVICIOS:
        servicio(nombre, "validar", datos[nombre])


def respaldar(directorio, estado, identidad):
    nombre = datetime.now().strftime("biblio-%Y%m%d-%H%M%S-%f.json")
    ruta = directorio / nombre
    contenido = {
        "version": 1, "raiz": str(RAIZ), "guardado_en": datetime.now().astimezone().isoformat(),
        "cuentas": identidad["cuentas"], "servicios": estado,
    }
    temporal = ruta.with_suffix(".tmp")
    with temporal.open("x", encoding="utf-8") as archivo:
        json.dump(contenido, archivo, ensure_ascii=False, indent=2)
        archivo.flush()
        os.fsync(archivo.fileno())
    temporal.replace(ruta)
    if json.loads(ruta.read_text(encoding="utf-8")) != contenido:
        raise RuntimeError("No se pudo releer el respaldo")
    print(f"Respaldo recuperable: {ruta}", flush=True)
    for nombre, meta in estado.items():
        detalle = ", ".join(f"{meta['tablas'][tabla]}={len(filas)}" for tabla, filas in meta["datos"].items())
        print(f"  {nombre}/{meta['base']}: {detalle}", flush=True)
    return ruta


def datos_respaldo(ruta, estado, identidad):
    backup = json.loads(ruta.read_text(encoding="utf-8"))
    if backup.get("version") != 1 or Path(backup["raiz"]).resolve() != RAIZ:
        raise ValueError("El respaldo no corresponde a este checkout")
    anteriores = backup["cuentas"]
    if any(anteriores[correo]["id"] != cuenta["id"] for correo, cuenta in identidad["cuentas"].items()):
        raise ValueError("Los IDs de Identidad cambiaron desde el respaldo")
    servicios = backup["servicios"]
    for nombre, meta in estado.items():
        if any(servicios[nombre][campo] != meta[campo] for campo in ("base", "tablas")):
            raise ValueError(f"El esquema de {nombre} no coincide con el respaldo")
    return {nombre: servicios[nombre]["datos"] for nombre in SERVICIOS}


def reemplazar(datos):
    for nombre in reversed(SERVICIOS):
        servicio(nombre, "limpiar")
    for nombre in SERVICIOS:
        servicio(nombre, "cargar", datos[nombre])


def comprobar_resultado(datos, previsto):
    resultado = snapshots()
    for nombre, tablas in datos.items():
        reales = resultado[nombre]["datos"]
        for tabla, filas in tablas.items():
            if previsto and nombre == "circulacion" and tabla == "Sancion":
                generadas = [fila for fila in reales[tabla] if fila["prestamo_id"] == 3004 and fila["tipo"] == "BLOQUEO"]
                if len(generadas) != 1 or {**generadas[0], "sancion_id": None} != previsto:
                    raise RuntimeError("El worker no generó exactamente el bloqueo previsto")
                reales[tabla] = [fila for fila in reales[tabla] if fila not in generadas]
            if previsto and nombre == "circulacion" and tabla == "ControlLector":
                if len(reales[tabla]) != 1 or reales[tabla][0]["usuario_id"] != next(
                    fila["usuario_id"] for fila in tablas["Prestamo"] if fila["prestamo_id"] == 3004
                ):
                    raise RuntimeError("Control del lector inesperado")
            elif sorted(reales[tabla], key=lambda f: json.dumps(f, sort_keys=True)) != sorted(
                filas, key=lambda f: json.dumps(f, sort_keys=True),
            ):
                raise RuntimeError(f"La verificación de {nombre}/{tabla} no coincide")
    if not previsto:
        return
    copias = datos["inventario"]["Ejemplar"]
    abiertos = {
        fila["ejemplar_id"] for fila in datos["circulacion"]["Prestamo"] if fila["fecha_devolucion"] is None
    }
    ids = [fila["libro_id"] for fila in datos["catalogo"]["Libro"]]
    esperado = [
        {
            "libro_id": pk,
            "stock_total": sum(f["libro_id"] == pk and f["estado"] != "BAJA" for f in copias),
            "stock_disponible": sum(
                f["libro_id"] == pk and f["estado"] == "ACTIVO" and f["ejemplar_id"] not in abiertos
                for f in copias
            ),
        }
        for pk in ids
    ]
    if servicio("inventario", "existencias", ids) != esperado:
        raise RuntimeError("Las existencias por API interna no coinciden con el plan")


def api(ruta, token=None, estado=200):
    solicitud = Request("http://127.0.0.1:8000/api/" + ruta)
    solicitud.add_header("Origin", "http://localhost:4200")
    if token:
        solicitud.add_header("Authorization", f"Bearer {token}")
    try:
        respuesta = HTTP.open(solicitud, timeout=10)
    except HTTPError as error:
        respuesta = error
    with respuesta:
        if respuesta.status != estado:
            raise RuntimeError(f"{ruta}: HTTP {respuesta.status}, esperado {estado}")
        return json.load(respuesta) if estado == 200 else None


def verificar_api(cuentas, emitidos):
    bib, esme, saul = (emitidos[correo][0] for correo in (BIBLIOTECARIO, ESTUDIANTE, DOCENTE))
    if api("catalogo/?page=1&page_size=10", esme)["count"] != 18:
        raise RuntimeError("El catálogo público no mostró los 18 títulos")
    if api("libros/?page=2&page_size=10", bib)["count"] != 18:
        raise RuntimeError("Falló la segunda página de gestión de libros")
    for pk, total, disponibles in ((1001, 3, 2), (1002, 1, 0), (1003, 2, 0), (1017, 0, 0)):
        ficha = api(f"catalogo/{pk}/", esme)
        if (ficha["stock_total"], ficha["stock_disponible"]) != (total, disponibles):
            raise RuntimeError(f"Existencia pública incorrecta para libro {pk}")
    if api("ejemplares/?libro_id=1001", bib)["count"] != 4:
        raise RuntimeError("Inventario debe incluir las cuatro copias, incluida la baja")
    api("prestamos/?estado=todos", bib)
    api("prestamos/", esme, 403)
    api("internal/ejemplares/resolver/", bib, 404)
    for correo, token, elegible in ((ESTUDIANTE, esme, True), (DOCENTE, saul, False)):
        pk = cuentas[correo]["id"]
        if api("auth/me/", token)["usuario_id"] != pk:
            raise RuntimeError("La sesión de comprobación no corresponde a su lector")
        elegibilidad = api(f"prestamos/elegibilidad/?usuario_id={pk}&ejemplar_id=2011", bib)
        if elegibilidad["elegible"] is not elegible:
            raise RuntimeError(f"Elegibilidad inesperada para {correo}")
        cuenta = api("prestamos/mios/", token)["estado_cuenta"]
        resumen = api("sanciones/mias/", token)["resumen"]
        if cuenta["puede_solicitar"] is not elegible or resumen["monto_total_adeudado"] != ("0.00" if elegible else "25.00"):
            raise RuntimeError(f"Condiciones de cuenta inesperadas para {correo}")
    estimacion = api("devoluciones/prestamos-activos/?q=BT-03-02", bib)
    if estimacion["count"] != 1 or estimacion["results"][0]["monto_multa"] != "25.00":
        raise RuntimeError("La devolución en vivo no estima $25.00")
    resumen = api("sanciones/", bib)["resumen"]
    if resumen != {"multas_pendientes": 1, "monto_pendiente": "25.00", "bloqueos_vigentes": 1}:
        raise RuntimeError("Resumen administrativo incorrecto")


def principal():
    parser = argparse.ArgumentParser(description="Prepara o restaura la demostración local de BiblioTech.")
    parser.add_argument("--replace", action="store_true", help="Autoriza reemplazar las tablas de demostración")
    parser.add_argument("--restore", type=Path, help="Restaura un respaldo previo; requiere --replace")
    parser.add_argument("--backup-dir", type=Path, default=Path.home() / "BiblioTech-respaldos-locales")
    args = parser.parse_args()
    if args.restore and not args.replace:
        parser.error("--restore requiere --replace")
    directorio = args.backup_dir.resolve()
    if directorio == RAIZ or RAIZ in directorio.parents:
        parser.error("El respaldo debe quedar fuera del repositorio")
    comprobar_entorno()
    identidad = servicio("identidad", "identidad")
    estado = snapshots()
    fechas = {(meta["hoy"], meta["zona"]) for meta in estado.values()}
    if len(fechas) != 1:
        raise RuntimeError("Los servicios no comparten fecha local y zona horaria")
    fecha, zona = fechas.pop()
    if args.restore:
        datos = datos_respaldo(args.restore.resolve(), estado, identidad)
        previsto = None
    else:
        datos, previsto = crear_plan(
            date.fromisoformat(fecha), identidad["cuentas"],
            lambda limite: tuple(date.fromisoformat(f) for f in servicio("circulacion", "intervalo", limite.isoformat())),
        )
    validar_estructura(datos)
    print(f"Plan validado en {zona}, fecha {fecha}. Cuentas verificadas: {identidad['cuentas']}", flush=True)
    if not args.replace:
        print("Solo validación. Usa --replace para respaldar y aplicar.")
        return

    directorio.mkdir(parents=True, exist_ok=True)
    candado = directorio / ".carga-en-curso"
    with candado.open("x", encoding="utf-8") as bloqueo:
        bloqueo.write(str(RAIZ))
    try:
        gateway_activo = bool(compose("ps", "--status", "running", "-q", "api_gateway").strip())
        if gateway_activo:
            compose("stop", "api_gateway")
        seguro_publicar = True
        try:
            estado = snapshots()
            if any(meta["hoy"] != fecha or meta["zona"] != zona for meta in estado.values()):
                raise RuntimeError("Cambió la fecha local; vuelve a ejecutar la carga")
            ruta = respaldar(directorio, estado, identidad)
            originales = datos_respaldo(ruta, estado, identidad)
            validar_estructura(originales)
            try:
                seguro_publicar = False
                reemplazar(datos)
                if previsto:
                    servicio("circulacion", "worker")
                    primera = servicio("circulacion", "snapshot")["datos"]
                    servicio("circulacion", "worker")
                    if servicio("circulacion", "snapshot")["datos"] != primera:
                        raise RuntimeError("El worker cambió registros en su segunda ejecución")
                comprobar_resultado(datos, previsto)
                if servicio("identidad", "identidad") != identidad:
                    raise RuntimeError("Identidad cambió durante la carga")
                seguro_publicar = True
            except BaseException:
                print("Carga fallida; restaurando las filas respaldadas.", flush=True)
                reemplazar(originales)
                comprobar_resultado(originales, None)
                seguro_publicar = True
                raise
        finally:
            if seguro_publicar:
                compose("start", "api_gateway")

        if previsto:
            tokens = servicio("identidad", "tokens")
            try:
                verificar_api(identidad["cuentas"], tokens)
            finally:
                servicio("identidad", "retirar_tokens", tokens)
            if servicio("identidad", "identidad") != identidad:
                raise RuntimeError("Los registros de Identidad difieren después de la verificación")
        print("Carga y verificaciones completadas.", flush=True)
    finally:
        candado.unlink()


if __name__ == "__main__":
    try:
        principal()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
