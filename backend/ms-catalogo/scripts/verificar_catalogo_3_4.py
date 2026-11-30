#!/usr/bin/env python3
"""CATA09 (3.4): comprobaciones HTTP reales de Catálogo, solo lectura.

No crea usuarios, libros, ejemplares ni préstamos. Todas las credenciales se
leen desde el entorno o stdin; jamás se incorporan al informe JSON.
"""

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

MAX_BODY = 1024 * 1024
PASO = "APROBADO"
FALLO = "FALLIDO"
PENDIENTE = "PENDIENTE"


@dataclass
class Respuesta:
    status: int | None
    datos: object = None
    problema: str = ""


@dataclass
class Chequeo:
    nombre: str
    estado: str
    detalle: str


def _entero_no_negativo(valor):
    return type(valor) is int and valor >= 0


def validar_pagina(datos, limite=None):
    if not isinstance(datos, dict) or not {"count", "next", "previous", "results"} <= datos.keys():
        return False, "Faltan count, next, previous o results."
    if not _entero_no_negativo(datos["count"]):
        return False, "count debe ser un entero no negativo."
    if not isinstance(datos["results"], list):
        return False, "results debe ser una lista."
    if len(datos["results"]) > datos["count"]:
        return False, "Hay más resultados que count."
    if limite is not None and len(datos["results"]) > limite:
        return False, "La página excede el tamaño solicitado."
    if any(datos[key] is not None and not isinstance(datos[key], str) for key in ("next", "previous")):
        return False, "next y previous deben ser URL o null."
    return True, "Contrato paginado válido."


def validar_libro(datos):
    if not isinstance(datos, dict):
        return False, "Cada libro debe ser un objeto."
    for campo in ("libro_id", "titulo", "isbn", "autores", "categorias", "stock_total", "stock_disponible"):
        if campo not in datos:
            return False, f"Falta {campo} en un libro."
    if type(datos["libro_id"]) is not int or datos["libro_id"] <= 0:
        return False, "libro_id debe ser entero positivo."
    if not isinstance(datos["titulo"], str) or not isinstance(datos["isbn"], str):
        return False, "Título e ISBN deben ser cadenas."
    if not isinstance(datos["autores"], list) or not isinstance(datos["categorias"], list):
        return False, "Autores y categorías deben ser listas."
    total, disponible = datos["stock_total"], datos["stock_disponible"]
    if not (_entero_no_negativo(total) and _entero_no_negativo(disponible)
            and disponible <= total):
        return False, "Existencias inválidas o mayores al stock total."
    for coleccion, id_nombre, texto in (("autores", "autor_id", "nombre"),
                                         ("categorias", "categoria_id", "nombre_categoria")):
        for elemento in datos[coleccion]:
            if (not isinstance(elemento, dict)
                    or type(elemento.get(id_nombre)) is not int
                    or elemento[id_nombre] <= 0
                    or not isinstance(elemento.get(texto), str)):
                return False, f"Relación inválida en {coleccion}."
    return True, "Bibliografía y existencias válidas."


def validar_filtros(datos):
    if not isinstance(datos, dict):
        return False, "Los filtros deben ser un objeto JSON."
    for nombre, pk, texto in (("autores", "autor_id", "nombre"),
                              ("categorias", "categoria_id", "nombre_categoria")):
        items = datos.get(nombre)
        if not isinstance(items, list):
            return False, f"{nombre} debe ser una lista."
        for item in items:
            if (not isinstance(item, dict)
                    or type(item.get(pk)) is not int or item[pk] <= 0
                    or not isinstance(item.get(texto), str)):
                return False, f"Elemento inválido en {nombre}."
    return True, "Filtros de autores y categorías válidos."


def validar_resolucion(datos, solicitados):
    if not isinstance(datos, dict):
        return False, "La respuesta interna debe ser un objeto."
    libros, faltantes = datos.get("libros"), datos.get("no_encontrados")
    if not isinstance(libros, list) or not isinstance(faltantes, list):
        return False, "Faltan libros o no_encontrados."
    encontrados = []
    for libro in libros:
        if not isinstance(libro, dict) or type(libro.get("libro_id")) is not int:
            return False, "Libro interno inválido."
        encontrados.append(libro["libro_id"])
    if any(type(pk) is not int for pk in faltantes):
        return False, "IDs no encontrados inválidos."
    if (len(set(encontrados + faltantes)) != len(encontrados) + len(faltantes)
            or set(encontrados + faltantes) != set(solicitados)):
        return False, "Los IDs devueltos no cubren exactamente la solicitud."
    return True, "Resolución interna preserva la cobertura de IDs."


class Verificador:
    def __init__(self, gateway, catalogo, timeout=4, lector="", bibliotecario="", clave_interna=""):
        self.gateway = gateway.rstrip("/")
        self.catalogo = catalogo.rstrip("/")
        self.timeout = timeout
        self.lector = lector.strip()
        self.bibliotecario = bibliotecario.strip()
        self.clave_interna = clave_interna.strip()
        self.chequeos = []

    def _peticion(self, base, ruta, metodo="GET", token="", clave="", cuerpo=None):
        encabezados = {"Accept": "application/json"}
        if base == self.gateway and urlsplit(base).hostname == "api_gateway":
            encabezados["Host"] = "localhost"
        if token:
            encabezados["Authorization"] = "Bearer " + token
        if clave:
            encabezados["X-Internal-Service-Key"] = clave
        contenido = None
        if cuerpo is not None:
            encabezados["Content-Type"] = "application/json"
            contenido = json.dumps(cuerpo).encode("utf-8")
        solicitud = Request(base + ruta, method=metodo, data=contenido, headers=encabezados)
        try:
            with urlopen(solicitud, timeout=self.timeout) as respuesta:
                status = respuesta.status
                datos_crudos = respuesta.read(MAX_BODY + 1)
        except HTTPError as error:
            return Respuesta(error.code)
        except (URLError, TimeoutError, OSError, ValueError) as error:
            # No incluir URLs, cabeceras ni texto del proveedor en informes.
            return Respuesta(None, problema=type(error).__name__)
        if len(datos_crudos) > MAX_BODY:
            return Respuesta(status, problema="Respuesta mayor a 1 MiB")
        if not datos_crudos:
            return Respuesta(status)
        try:
            return Respuesta(status, json.loads(datos_crudos))
        except (ValueError, UnicodeError):
            return Respuesta(status, problema="JSON inválido")

    def _registrar(self, nombre, estado, detalle):
        self.chequeos.append(Chequeo(nombre, estado, detalle))

    def _esperar(self, nombre, respuesta, esperado, validador=None, dependencia=False):
        if respuesta.status is None:
            self._registrar(nombre, FALLO, "Sin conexión HTTP: " + respuesta.problema)
            return False
        if dependencia and respuesta.status == 503:
            self._registrar(nombre, PENDIENTE, "HTTP 503: dependencia real no disponible; verificar Identidad/Circulación")
            return False
        if respuesta.status != esperado:
            self._registrar(nombre, FALLO, f"HTTP {respuesta.status}; se esperaba {esperado}")
            return False
        if validador:
            if respuesta.problema:
                self._registrar(nombre, FALLO, respuesta.problema)
                return False
            valido, detalle = validador(respuesta.datos)
            self._registrar(nombre, PASO if valido else FALLO, detalle)
            return valido
        self._registrar(nombre, PASO, f"HTTP {esperado} esperado")
        return True

    def ejecutar(self):
        # Salud directa: no hay gateway de por medio.
        for ruta, nombre in (("/health/live/", "salud_live"),
                             ("/health/ready/", "salud_ready_mysql")):
            self._esperar(nombre, self._peticion(self.catalogo, ruta), 200)

        # Seguridad pública: probada aun sin tokens ni dependencias activas.
        for ruta, nombre, metodo, cuerpo in (
            ("/api/internal/libros/1/", "gateway_bloquea_interno_get", "GET", None),
            ("/api/internal/libros/resolver/", "gateway_bloquea_interno_post", "POST", {"libros_ids": [1]}),
        ):
            self._esperar(nombre, self._peticion(self.gateway, ruta, metodo=metodo, clave=self.clave_interna, cuerpo=cuerpo), 404)
        for ruta, nombre in (("/api/catalogo/filtros/", "filtros_sin_bearer"),
                             ("/api/catalogo/", "catalogo_sin_bearer"),
                             ("/api/libros/", "administracion_sin_bearer")):
            self._esperar(nombre, self._peticion(self.gateway, ruta), 401)
        self._esperar("interno_directo_sin_clave",
                      self._peticion(self.catalogo, "/api/internal/libros/1/"), 403)

        # Autorización de consumidores REST internos sin token de usuario.
        if self.clave_interna:
            solicitud = [1, 2]
            respuesta = self._peticion(self.catalogo, "/api/internal/libros/resolver/", metodo="POST",
                                       clave=self.clave_interna, cuerpo={"libros_ids": solicitud})
            self._esperar("interno_resolver_con_clave", respuesta, 200,
                          lambda datos: validar_resolucion(datos, solicitud))
        else:
            self._registrar("interno_resolver_con_clave", PENDIENTE,
                            "No se configuró CATALOGO_INTERNAL_API_KEY")

        if not self.lector:
            for nombre in ("lector_filtros", "lector_catalogo", "lector_solo_disponibles",
                           "lector_detalle_inexistente", "lector_sin_administracion", "lector_detalle_real",
                           "existencias_reales"):
                self._registrar(nombre, PENDIENTE, "Falta token real de estudiante o docente")
        else:
            respuesta = self._peticion(self.gateway, "/api/catalogo/filtros/", token=self.lector)
            self._esperar("lector_filtros", respuesta, 200, validar_filtros, dependencia=True)

            respuesta = self._peticion(self.gateway, "/api/catalogo/?page_size=2", token=self.lector)

            def validar_catalogo(datos):
                valido, detalle = validar_pagina(datos, 2)
                if not valido:
                    return valido, detalle
                for item in datos["results"]:
                    valido, detalle = validar_libro(item)
                    if not valido:
                        return valido, detalle
                return True, "Paginación, relaciones y existencias consistentes."

            completo = self._esperar("lector_catalogo", respuesta, 200,
                                      validar_catalogo, dependencia=True)
            if completo and respuesta.datos["results"]:
                pk = respuesta.datos["results"][0]["libro_id"]
                detalle = self._peticion(self.gateway, f"/api/catalogo/{pk}/", token=self.lector)
                self._esperar("lector_detalle_real", detalle, 200,
                              lambda datos: validar_detalle(datos, pk), dependencia=True)
            elif completo:
                self._registrar("lector_detalle_real", PENDIENTE,
                                "Catálogo sin libros: no se ha probado el detalle con existencias")
            else:
                self._registrar("lector_detalle_real", PENDIENTE,
                                "Depende de obtener primero un listado válido")
            if completo and not respuesta.datos["results"]:
                self._registrar("existencias_reales", PENDIENTE,
                                "Catálogo vacío: una respuesta 200 no demuestra conexión con Circulación")
            elif completo:
                self._registrar("existencias_reales", PASO,
                                "Se recibieron existencias a través del gateway (confirmar origen en Circulación)")
            else:
                self._registrar("existencias_reales", PENDIENTE,
                                "No se verificaron existencias desde Circulación")

            respuesta = self._peticion(self.gateway, "/api/catalogo/?solo_disponibles=true&page_size=2", token=self.lector)

            def validar_disponibles(datos):
                valido, detalle = validar_catalogo(datos)
                if not valido:
                    return valido, detalle
                if any(item["stock_disponible"] == 0 for item in datos["results"]):
                    return False, "Se incluyó un libro sin disponibilidad inmediata."
                return True, "Filtro de disponibilidad y paginación válidos."

            self._esperar("lector_solo_disponibles", respuesta, 200,
                          validar_disponibles, dependencia=True)
            self._esperar("lector_detalle_inexistente",
                          self._peticion(self.gateway, "/api/catalogo/999999999/", token=self.lector),
                          404, dependencia=True)
            self._esperar("lector_sin_administracion",
                          self._peticion(self.gateway, "/api/libros/", token=self.lector),
                          403, dependencia=True)

        if not self.bibliotecario:
            for nombre in ("bibliotecario_libros", "bibliotecario_autores", "bibliotecario_categorias"):
                self._registrar(nombre, PENDIENTE, "Falta token real de bibliotecario")
        else:
            for ruta, nombre in (("/api/libros/", "bibliotecario_libros"),
                                 ("/api/autores/", "bibliotecario_autores"),
                                 ("/api/categorias/", "bibliotecario_categorias")):
                self._esperar(nombre, self._peticion(self.gateway, ruta, token=self.bibliotecario),
                              200, validar_pagina, dependencia=True)
        return self.informe()

    def informe(self):
        pruebas = [asdict(prueba) for prueba in self.chequeos]
        resumen = {estado: sum(p["estado"] == estado for p in pruebas)
                   for estado in (PASO, FALLO, PENDIENTE)}
        return {"tipo": "cata09-verificacion-real", "fecha_utc": datetime.now(timezone.utc).isoformat(),
                "gateway": self.gateway, "catalogo_directo": self.catalogo,
                "resumen": resumen, "pruebas": pruebas}


def validar_detalle(datos, pk):
    valido, detalle = validar_libro(datos)
    if not valido:
        return valido, detalle
    if datos["libro_id"] != pk:
        return False, "El detalle devolvió un ID diferente al solicitado."
    return True, "Detalle real y existencias consistentes."


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", default="http://api_gateway:80")
    parser.add_argument("--catalogo", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=float, default=4)
    parser.add_argument("--lector-stdin", action="store_true", help="Leer token lector desde una línea de stdin")
    parser.add_argument("--bibliotecario-stdin", action="store_true", help="Leer token bibliotecario desde una línea de stdin")
    parser.add_argument("--json", action="store_true", help="Emitir un informe JSON sin credenciales")
    parser.add_argument("--estricto", action="store_true", help="Retornar código 2 también si hay pendientes")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("El timeout debe ser mayor a cero")
    lector = os.getenv("CATALOGO_TOKEN_LECTOR", "")
    bibliotecario = os.getenv("CATALOGO_TOKEN_BIBLIOTECARIO", "")
    if args.lector_stdin:
        lector = sys.stdin.readline().strip()
    if args.bibliotecario_stdin:
        bibliotecario = sys.stdin.readline().strip()
    v = Verificador(args.gateway, args.catalogo, timeout=args.timeout, lector=lector,
                    bibliotecario=bibliotecario,
                    clave_interna=os.getenv("CATALOGO_INTERNAL_API_KEY", ""))
    informe = v.ejecutar()
    if args.json:
        print(json.dumps(informe, ensure_ascii=False, indent=2))
    else:
        for prueba in informe["pruebas"]:
            print(f'{prueba["estado"]:<10} {prueba["nombre"]}: {prueba["detalle"]}')
        r = informe["resumen"]
        print(f'RESUMEN: {r[PASO]} aprobadas, {r[FALLO]} fallidas, {r[PENDIENTE]} pendientes.')
        if r[PENDIENTE]:
            print("PENDIENTE no equivale a prueba aprobada ni permite cerrar la integración real.")
    if informe["resumen"][FALLO]:
        return 1
    if args.estricto and informe["resumen"][PENDIENTE]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
