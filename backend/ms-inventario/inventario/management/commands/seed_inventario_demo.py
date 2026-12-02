"""Carga ejemplares de demostración coherentes con el seed bibliográfico de Catálogo."""

import json
import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from inventario.clients.catalogo_client import CatalogoClient, CatalogoNoDisponible
from inventario.models import Ejemplar, EstadoEjemplar


TITULOS_CATALOGO_DEMO = [
    "Arquitectura de software: fundamentos",
    "Bases de datos relacionales",
    "Redes de computadoras",
    "Programación con Python",
    "Algoritmos y estructuras",
    "Ingeniería de software aplicada",
    "Matemáticas discretas",
    "Introducción a la física",
    "Historia de la ciencia",
    "Literatura contemporánea",
    "Diseño de interfaces",
    "Seguridad informática",
    "Inteligencia artificial",
    "Estadística para ingeniería",
    "Sistemas operativos",
]

PERFILES_EJEMPLARES = {
    0: [EstadoEjemplar.ACTIVO, EstadoEjemplar.ACTIVO, EstadoEjemplar.MANTENIMIENTO, EstadoEjemplar.BAJA],
    1: [EstadoEjemplar.ACTIVO, EstadoEjemplar.ACTIVO],
    2: [EstadoEjemplar.MANTENIMIENTO],
    3: [EstadoEjemplar.BAJA],
    4: [],
}


def isbn_catalogo_demo(indice: int) -> str:
    """Reproduce los ISBN-13 deterministas del seed de Catálogo."""
    base = f"97800000{indice:04d}"
    digito = (-sum(int(n) * (1 if pos % 2 == 0 else 3) for pos, n in enumerate(base))) % 10
    return f"{base}{digito}"


def codigo_inventario_demo(indice_libro: int, numero_copia: int) -> str:
    """Genera códigos deterministas compatibles con el monolito (<= 15 caracteres)."""
    return f"CATDEMO{indice_libro:02d}-{numero_copia}"


def _leer_manifiesto_json(ruta_manifiesto: str):
    if ruta_manifiesto == "-":
        contenido = sys.stdin.read()
    else:
        ruta = Path(ruta_manifiesto)
        if not ruta.is_file():
            raise CommandError(f"No existe el archivo de manifiesto: {ruta_manifiesto}")
        contenido = ruta.read_text(encoding="utf-8")

    try:
        datos = json.loads(contenido)
    except ValueError as exc:
        raise CommandError(f"El manifiesto de Catálogo no contiene JSON válido: {exc}") from exc

    if isinstance(datos, dict) and isinstance(datos.get("libros"), list):
        registros = datos["libros"]
    elif isinstance(datos, list):
        registros = datos
    else:
        raise CommandError(
            "El manifiesto debe ser una lista JSON o un objeto con la clave 'libros'."
        )

    mapa_isbn_id = {}
    ids_vistos = {}
    for pos, entrada in enumerate(registros, start=1):
        if not isinstance(entrada, dict):
            raise CommandError(f"Entrada #{pos} del manifiesto no es un objeto JSON.")
        libro_id = entrada.get("libro_id")
        isbn_raw = entrada.get("isbn")
        if type(libro_id) is not int or libro_id < 1:
            raise CommandError(
                f"Entrada #{pos} del manifiesto tiene 'libro_id' inválido: {libro_id!r}."
            )
        if not isinstance(isbn_raw, str) or not isbn_raw.strip():
            raise CommandError(f"Entrada #{pos} del manifiesto tiene 'isbn' inválido.")
        isbn = isbn_raw.strip()

        if isbn in mapa_isbn_id and mapa_isbn_id[isbn] != libro_id:
            raise CommandError(
                f"El manifiesto contiene el ISBN '{isbn}' repetido con distintos libro_id."
            )
        if libro_id in ids_vistos and ids_vistos[libro_id] != isbn:
            raise CommandError(
                f"El manifiesto contiene el libro_id {libro_id} repetido con distintos ISBN."
            )
        mapa_isbn_id[isbn] = libro_id
        ids_vistos[libro_id] = isbn

    return mapa_isbn_id


class Command(BaseCommand):
    help = (
        "Genera ejemplares de demostración idempotentes asociados a libros reales "
        "de Catálogo validados por contrato REST interno."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--catalogo-manifest",
            required=True,
            help=(
                "Ruta al manifiesto JSON de solo lectura exportado desde ms-catalogo "
                "(con pares libro_id e isbn), o '-' para leer desde stdin."
            ),
        )

    def handle(self, *args, **options):
        mapa_isbn_id = _leer_manifiesto_json(options["catalogo_manifest"])

        # 1. Resolver ISBN esperados contra el manifiesto antes de tocar BD o red.
        libros_esperados = []
        isbn_faltantes = []
        for indice, titulo in enumerate(TITULOS_CATALOGO_DEMO, start=1):
            isbn = isbn_catalogo_demo(indice)
            libro_id = mapa_isbn_id.get(isbn)
            if libro_id is None:
                isbn_faltantes.append(isbn)
                continue
            libros_esperados.append(
                {
                    "indice": indice,
                    "titulo": titulo,
                    "isbn": isbn,
                    "libro_id": libro_id,
                    "estados": PERFILES_EJEMPLARES[(indice - 1) % 5],
                }
            )

        if isbn_faltantes:
            raise CommandError(
                "El manifiesto de Catálogo no incluye todos los libros de demostración "
                f"esperados. Faltan ISBN: {', '.join(isbn_faltantes)}"
            )

        # 2. Validar todos los libro_id contra la API interna REST de Catálogo.
        ids_a_validar = [item["libro_id"] for item in libros_esperados]
        try:
            resolucion = CatalogoClient().resolver_libros(ids_a_validar)
        except CatalogoNoDisponible as exc:
            raise CommandError(f"No fue posible validar libros en Catálogo: {exc}") from exc

        if resolucion["no_encontrados"]:
            raise CommandError(
                "Catálogo reportó libros inexistentes para los IDs del manifiesto: "
                f"{resolucion['no_encontrados']}"
            )

        libros_remotos = resolucion["libros"]
        for item in libros_esperados:
            remoto = libros_remotos.get(item["libro_id"])
            if remoto is None:
                raise CommandError(
                    f"Catálogo no devolvió información para libro_id={item['libro_id']}."
                )
            if remoto["isbn"].strip() != item["isbn"]:
                raise CommandError(
                    f"Desajuste de ISBN para libro_id={item['libro_id']}: "
                    f"manifiesto='{item['isbn']}', catálogo='{remoto['isbn']}'."
                )

        # 3. Persistir ejemplares de forma atómica e idempotente.
        creados = 0
        omitidos = 0
        conteo_estados = {estado: 0 for estado in EstadoEjemplar.values}

        with transaction.atomic():
            for item in libros_esperados:
                for copia_num, estado in enumerate(item["estados"], start=1):
                    codigo = codigo_inventario_demo(item["indice"], copia_num)
                    ejemplar, nuevo = Ejemplar.objects.get_or_create(
                        codigo_inventario=codigo,
                        defaults={
                            "libro_id": item["libro_id"],
                            "estado": estado,
                        },
                    )
                    if not nuevo:
                        if ejemplar.libro_id != item["libro_id"]:
                            raise CommandError(
                                f"Conflicto en código de inventario '{codigo}': ya existe "
                                f"asociado a libro_id={ejemplar.libro_id}, pero corresponde "
                                f"a libro_id={item['libro_id']} ({item['isbn']}). "
                                "No se aplicaron cambios."
                            )
                        omitidos += 1
                    else:
                        creados += 1

                    conteo_estados[ejemplar.estado] = conteo_estados.get(ejemplar.estado, 0) + 1

        libros_con_ejemplares = sum(1 for item in libros_esperados if item["estados"])
        libros_sin_ejemplares = len(libros_esperados) - libros_con_ejemplares

        self.stdout.write(
            self.style.SUCCESS(
                "Seed de Inventario aplicado: "
                f"{creados} ejemplares nuevos, {omitidos} omitidos (conservados); "
                f"{libros_con_ejemplares} libros con ejemplares y "
                f"{libros_sin_ejemplares} libros sin ejemplares. "
                f"Distribución actual -> ACTIVO={conteo_estados[EstadoEjemplar.ACTIVO]}, "
                f"MANTENIMIENTO={conteo_estados[EstadoEjemplar.MANTENIMIENTO]}, "
                f"BAJA={conteo_estados[EstadoEjemplar.BAJA]}."
            )
        )
