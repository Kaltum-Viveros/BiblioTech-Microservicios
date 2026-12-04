from collections import Counter
from datetime import timedelta
from decimal import Decimal


ESTUDIANTE = "esme@bibliotech.com"
DOCENTE = "saul@bibliotech.com"
BIBLIOTECARIO = "kalt@bibliotech.com"

# El último campo identifica la edición solo cuando se verificó con el editor.
TITULOS = (
    ("1984", "George Orwell", "Distopía", "9780451524935"),
    ("Rebelión en la granja", "George Orwell", "Distopía", None),
    ("Pride and Prejudice", "Jane Austen", "Clásicos", "9780141439518"),
    ("Frankenstein", "Mary Shelley", "Ciencia ficción", "9780141393391"),
    ("The Great Gatsby", "F. Scott Fitzgerald", "Clásicos", "9781101908297"),
    ("Cien años de soledad", "Gabriel García Márquez", "Literatura latinoamericana", None),
    ("El amor en los tiempos del cólera", "Gabriel García Márquez", "Literatura latinoamericana", None),
    ("Pedro Páramo", "Juan Rulfo", "Literatura latinoamericana", None),
    ("El llano en llamas", "Juan Rulfo", "Cuento", None),
    ("Ficciones", "Jorge Luis Borges", "Cuento", None),
    ("Rayuela", "Julio Cortázar", "Literatura latinoamericana", None),
    ("La casa de los espíritus", "Isabel Allende", "Literatura latinoamericana", None),
    ("Don Quijote de la Mancha", "Miguel de Cervantes", "Clásicos", None),
    ("El principito", "Antoine de Saint-Exupéry", "Literatura juvenil", None),
    ("La metamorfosis", "Franz Kafka", "Clásicos", None),
    ("Fahrenheit 451", "Ray Bradbury", "Distopía", None),
    ("Veinte mil leguas de viaje submarino", "Julio Verne", "Ciencia ficción", None),
    ("Mujercitas", "Louisa May Alcott", "Literatura juvenil", None),
)
ACTIVO = "ACTIVO"


def isbn_demo(indice):
    base = f"97800000{indice:04d}"
    digito = -sum(int(n) * (1 if i % 2 == 0 else 3) for i, n in enumerate(base)) % 10
    return f"{base}{digito}"


def identificar(valores):
    return {valor: i for i, valor in enumerate(dict.fromkeys(valores), 1001)}


def crear_plan(hoy, cuentas, intervalo):
    autores = identificar(titulo[1] for titulo in TITULOS)
    categorias = identificar(titulo[2] for titulo in TITULOS)
    catalogo = {
        "Autor": [
            {"autor_id": pk, "nombre": nombre, "fecha_nacimiento": None, "nacionalidad": None}
            for nombre, pk in autores.items()
        ],
        "Categoria": [{"categoria_id": pk, "nombre_categoria": nombre} for nombre, pk in categorias.items()],
        "Libro": [], "LibroAutor": [], "CategoriaLibro": [],
    }
    for i, (titulo, autor, categoria, edicion) in enumerate(TITULOS, 1):
        pk = 1000 + i
        catalogo["Libro"].append({
            "libro_id": pk, "titulo": titulo, "isbn": edicion or isbn_demo(i), "fecha_publicacion": None,
        })
        catalogo["LibroAutor"].append({"id": pk, "libro_id": pk, "autor_id": autores[autor]})
        catalogo["CategoriaLibro"].append({"id": pk, "libro_id": pk, "categoria_id": categorias[categoria]})

    copias = []
    for libro in range(1, 17):
        estados = {
            1: (ACTIVO, ACTIVO, "MANTENIMIENTO", "BAJA"),
            2: ("MANTENIMIENTO", "BAJA"),
            3: (ACTIVO, ACTIVO),
            4: (ACTIVO, "MANTENIMIENTO"),
            6: (ACTIVO, ACTIVO),
            9: (ACTIVO, "BAJA"),
        }.get(libro, (ACTIVO,))
        for n, estado in enumerate(estados, 1):
            copias.append({
                "ejemplar_id": 2000 + 10 * libro + n, "libro_id": 1000 + libro,
                "codigo_inventario": f"BT-{libro:02d}-{n:02d}", "estado": estado,
            })

    esme, saul = (cuentas[correo]["id"] for correo in (ESTUDIANTE, DOCENTE))
    limite_bloqueo = hoy - timedelta(days=35)
    inicio, fin = intervalo(limite_bloqueo)
    if not inicio <= hoy <= fin:
        raise ValueError("La fecha elegida no produjo un bloqueo vigente")
    prestamos = []
    sanciones = []

    def prestamo(pk, lector, ejemplar, limite, devolucion=None, pago=None):
        prestamos.append({
            "prestamo_id": pk, "usuario_id": lector, "ejemplar_id": ejemplar,
            "ejemplar_activo_id": ejemplar if devolucion is None else None,
            "fecha_prestamo": (limite - timedelta(days=30)).isoformat(),
            "fecha_limite": limite.isoformat(),
            "fecha_devolucion": devolucion.isoformat() if devolucion else None,
        })
        dias = (devolucion - limite).days if devolucion else 0
        if dias > 0:
            sanciones.append({
                "sancion_id": 5000 + pk - 3000, "prestamo_id": pk, "tipo": "ECONOMICA",
                "monto": f"{Decimal(5) * dias:.2f}", "fecha_pago": pago.isoformat() if pago else None,
                "fecha_inicio_bloqueo": None, "fecha_fin_bloqueo": None,
            })

    prestamo(3001, esme, 2031, hoy + timedelta(days=10))
    prestamo(3002, esme, 2051, hoy - timedelta(days=22), hoy - timedelta(days=23))
    prestamo(3003, esme, 2061, hoy - timedelta(days=19), hoy - timedelta(days=16), hoy - timedelta(days=12))
    prestamo(3004, saul, 2041, limite_bloqueo)  # El worker genera este bloqueo.
    prestamo(3005, saul, 2032, hoy - timedelta(days=5))  # Devolución en vivo.
    prestamo(3006, saul, 2071, hoy - timedelta(days=15), hoy - timedelta(days=10))
    limite_historico = hoy - timedelta(days=100)
    prestamo(3007, saul, 2081, limite_historico, hoy - timedelta(days=60), hoy - timedelta(days=54))
    prestamo(3008, saul, 2091, hoy - timedelta(days=28), hoy - timedelta(days=28))
    inicio_anterior, fin_anterior = intervalo(limite_historico)
    if fin_anterior >= hoy:
        raise ValueError("El bloqueo histórico debe estar concluido")
    sanciones.append(bloqueo(5100, 3007, inicio_anterior, fin_anterior))
    previsto = bloqueo(None, 3004, inicio, fin)
    datos = {
        "catalogo": catalogo,
        "inventario": {"Ejemplar": copias},
        "circulacion": {
            "Prestamo": prestamos, "Sancion": sanciones, "ControlLector": [], "ControlEjemplar": [],
        },
    }
    validar(datos, cuentas, hoy)
    return datos, previsto


def bloqueo(pk, prestamo_id, inicio, fin):
    return {
        "sancion_id": pk, "prestamo_id": prestamo_id, "tipo": "BLOQUEO", "monto": None,
        "fecha_pago": None, "fecha_inicio_bloqueo": inicio.isoformat(), "fecha_fin_bloqueo": fin.isoformat(),
    }


def validar(datos, cuentas, hoy):
    from datetime import date

    catalogo, circulacion = datos["catalogo"], datos["circulacion"]
    libros = catalogo["Libro"]
    isbns = {libro["isbn"] for libro in libros}
    if not 15 <= len(libros) <= 20 or len(isbns) != len(libros) or any(
        len(isbn) != 13 or sum(int(n) * (1 if j % 2 == 0 else 3) for j, n in enumerate(isbn)) % 10
        for isbn in isbns
    ):
        raise ValueError("ISBN duplicado o inválido")
    ids_libros = {libro["libro_id"] for libro in libros}
    for tabla, campo, destino in (
        ("LibroAutor", "autor_id", "Autor"), ("CategoriaLibro", "categoria_id", "Categoria"),
    ):
        ids = {fila[campo] for fila in catalogo[destino]}
        if {fila["libro_id"] for fila in catalogo[tabla]} != ids_libros or any(
            fila[campo] not in ids for fila in catalogo[tabla]
        ):
            raise ValueError(f"Referencia bibliográfica inválida: {tabla}")
    filas_copias = datos["inventario"]["Ejemplar"]
    copias = {fila["ejemplar_id"]: fila for fila in filas_copias}
    if len(copias) != len(filas_copias) or len({fila["codigo_inventario"] for fila in filas_copias}) != len(copias):
        raise ValueError("Ejemplares duplicados")
    if any(fila["libro_id"] not in ids_libros for fila in filas_copias):
        raise ValueError("Ejemplar sin libro")
    lectores = {cuentas[correo]["id"]: cuentas[correo]["limite"] for correo in (ESTUDIANTE, DOCENTE)}
    abiertos = set()
    cupos = Counter()
    prestamos = {fila["prestamo_id"]: fila for fila in circulacion["Prestamo"]}
    for fila in prestamos.values():
        copia, lector = fila["ejemplar_id"], fila["usuario_id"]
        fecha, limite = map(date.fromisoformat, (fila["fecha_prestamo"], fila["fecha_limite"]))
        if copia not in copias or lector not in lectores or fecha > hoy or limite - fecha != timedelta(days=30):
            raise ValueError("Préstamo con referencia o fecha inválida")
        if fila["fecha_devolucion"] is None:
            if copia in abiertos or copias[copia]["estado"] != ACTIVO or fila["ejemplar_activo_id"] != copia:
                raise ValueError("Préstamo abierto incompatible con su ejemplar")
            abiertos.add(copia)
            cupos[lector] += 1
        elif not fecha <= date.fromisoformat(fila["fecha_devolucion"]) <= hoy or fila["ejemplar_activo_id"] is not None:
            raise ValueError("Devolución incoherente")
    if any(cupos[lector] > limite for lector, limite in lectores.items()) or cupos[cuentas[ESTUDIANTE]["id"]] >= cuentas[ESTUDIANTE]["limite"]:
        raise ValueError("Los límites reales de lectores no permiten estos escenarios")
    for sancion in circulacion["Sancion"]:
        fila = prestamos[sancion["prestamo_id"]]
        if sancion["tipo"] == "ECONOMICA":
            devuelta = date.fromisoformat(fila["fecha_devolucion"])
            atraso = (devuelta - date.fromisoformat(fila["fecha_limite"])).days
            pago = sancion["fecha_pago"]
            if atraso <= 0 or Decimal(sancion["monto"]) != atraso * 5 or (pago and not devuelta <= date.fromisoformat(pago) <= hoy):
                raise ValueError("Multa o pago incoherente")
