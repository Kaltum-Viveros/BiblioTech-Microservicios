# Ejecutado dentro del contenedor Django de cada servicio por demo_bibliotech.py.
import json
import sys
from datetime import timedelta
from hashlib import sha256

from django.apps import apps
from django.core.management import call_command
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone


MODELOS = {
    "catalogo": ("Autor", "Categoria", "Libro", "LibroAutor", "CategoriaLibro"),
    "inventario": ("Ejemplar",),
    "circulacion": ("Prestamo", "Sancion", "ControlLector", "ControlEjemplar"),
}
CUENTAS = {
    "esme@bibliotech.com": "estudiante",
    "saul@bibliotech.com": "docente",
    "kalt@bibliotech.com": "bibliotecario",
}


def instantanea(modelos):
    return {
        modelo.__name__: list(modelo.objects.order_by("pk").values())
        for modelo in modelos
    }


def identidad():
    usuario = apps.get_model("identidad", "Usuario")
    rol = apps.get_model("identidad", "Rol")
    token = apps.get_model("identidad", "TokenAcceso")
    cuentas = {}
    for correo, esperado in CUENTAS.items():
        fila = usuario.objects.select_related("rol").get(email__iexact=correo)
        if fila.rol.nombre.strip().casefold() != esperado:
            raise ValueError(f"Rol inesperado para {correo}")
        cuentas[correo] = {"id": fila.pk, "rol": esperado, "limite": fila.rol.limite_prestamos_activos}
    huella = sha256(json.dumps(
        instantanea([usuario, rol, token]), cls=DjangoJSONEncoder, sort_keys=True,
    ).encode()).hexdigest()
    return {"cuentas": cuentas, "huella": huella}


def modelos_y_tablas(servicio):
    modelos = [apps.get_model(servicio, nombre) for nombre in MODELOS[servicio]]
    tablas = set(connection.introspection.table_names())
    for modelo in modelos:
        if modelo._meta.db_table not in tablas:
            raise ValueError(f"Falta tabla de {modelo.__name__}")
        with connection.cursor() as cursor:
            columnas = {col.name for col in connection.introspection.get_table_description(
                cursor, modelo._meta.db_table,
            )}
        if not {campo.column for campo in modelo._meta.concrete_fields} <= columnas:
            raise ValueError(f"Esquema incompatible: {modelo.__name__}")
    return modelos


def instancias(modelos, datos):
    if set(datos) != {modelo.__name__ for modelo in modelos}:
        raise ValueError("Conjunto de modelos incompatible")
    resultado = []
    for modelo in modelos:
        campos = {campo.attname: campo for campo in modelo._meta.concrete_fields}
        objetos = []
        for fila in datos[modelo.__name__]:
            if set(fila) != set(campos):
                raise ValueError(f"Campos incompatibles: {modelo.__name__}")
            objetos.append(modelo(**{clave: campos[clave].to_python(valor) for clave, valor in fila.items()}))
        resultado.append((modelo, objetos))
    return resultado


def ejecutar(peticion):
    servicio, modo = peticion["servicio"], peticion["modo"]
    if connection.vendor != "mysql" or connection.settings_dict["HOST"] != f"db-{servicio}":
        raise ValueError("La base no corresponde al servicio Compose local")
    if MigrationExecutor(connection).migration_plan(MigrationExecutor(connection).loader.graph.leaf_nodes()):
        raise ValueError("Existen migraciones pendientes")
    if servicio == "identidad":
        if modo == "identidad":
            return identidad()
        if modo == "tokens":
            from identidad.repositories.auth_repository import DjangoTokenAccesoRepository
            usuario = apps.get_model("identidad", "Usuario")
            repo = DjangoTokenAccesoRepository()
            resultado = {}
            with transaction.atomic():
                for correo in CUENTAS:
                    plano, token = repo.crear(usuario.objects.get(email__iexact=correo), 0.1)
                    resultado[correo] = [plano, token.pk]
            return resultado
        if modo == "retirar_tokens":
            token = apps.get_model("identidad", "TokenAcceso")
            for plano, pk in peticion["datos"].values():
                token.objects.filter(pk=pk, token_hash=sha256(plano.encode()).hexdigest()).delete()
            return True
        raise ValueError("Operación de Identidad inválida")

    modelos = modelos_y_tablas(servicio)
    if modo == "snapshot":
        return {
            "base": connection.settings_dict["NAME"],
            "tablas": {modelo.__name__: modelo._meta.db_table for modelo in modelos},
            "datos": instantanea(modelos),
            "hoy": timezone.localdate(),
            "zona": timezone.get_current_timezone_name(),
        }
    if modo == "validar":
        instancias(modelos, peticion["datos"])
        return True
    if modo == "limpiar":
        with transaction.atomic():
            for modelo in reversed(modelos):
                modelo.objects.all().delete()
        return True
    if modo == "cargar":
        with transaction.atomic():
            for modelo, objetos in instancias(modelos, peticion["datos"]):
                modelo.objects.bulk_create(objetos)
        return True
    if servicio == "circulacion" and modo == "intervalo":
        from circulacion.services.prestamos import intervalo_bloqueo
        from datetime import date
        return intervalo_bloqueo(date.fromisoformat(peticion["datos"]))
    if servicio == "circulacion" and modo == "worker":
        from io import StringIO
        salida = StringIO()
        call_command("revisar_bloqueos", stdout=salida)
        return salida.getvalue().strip()
    if servicio == "inventario" and modo == "existencias":
        from inventario.services.disponibilidad_service import DisponibilidadService
        return DisponibilidadService().consultar_existencias_libros(peticion["datos"])
    raise ValueError("Operación inválida")


print(json.dumps(ejecutar(json.load(sys.stdin)), cls=DjangoJSONEncoder))
