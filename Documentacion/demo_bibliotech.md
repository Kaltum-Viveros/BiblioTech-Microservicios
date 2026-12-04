# Demostración local de BiblioTech

Desde PowerShell, abre el checkout de BiblioTech en la rama `dev` con el
stack principal iniciado en Docker Desktop. Usa Python 3.10 o posterior.

```powershell
python -B scripts/demo_bibliotech.py
python -B scripts/demo_bibliotech.py --replace
```

El primer comando solo valida. El segundo respalda cada tabla afectada en
`$env:USERPROFILE\BiblioTech-respaldos-locales` y luego reconstruye el conjunto.
Repite el segundo comando antes de otra presentación para recalcular las
fechas con la fecha local de Circulación y recuperar los escenarios iniciales.
Toma nota de la ruta de respaldo que imprime el comando. Cada ejecución genera
un archivo separado. Usa `--backup-dir` para elegir otra carpeta fuera del
repositorio. Evita escribir en el stack por sus puertos directos durante la
carga o la restauración. El orquestador detiene el gateway mientras modifica
las bases.

Para restaurar las filas y los IDs originales con un archivo específico:

```powershell
python -B scripts/demo_bibliotech.py --replace --restore 'C:/ruta/biblio-respaldo.json'
```

La restauración también respalda el estado que sustituye. Los contadores
de autoincremento de MySQL pueden conservar los valores más altos alcanzados.
Si el proceso se interrumpe de forma abrupta, verifica que el proceso terminó
antes de retirar el archivo `.carga-en-curso` de la carpeta de respaldos
y restaurar el respaldo impreso. Identidad queda fuera de la carga y de
la restauración. La validación pública usa sesiones temporales que retira
al terminar.

## Guion

| Escenario | Cuenta y referencia | Resultado inicial |
| --- | --- | --- |
| Catálogo paginado | Cualquier cuenta, 18 títulos | Segunda página en Catálogo y Gestión de libros |
| Copias de 1984 | Bibliotecario, `BT-01-01` a `BT-01-04` | Dos disponibles, una en mantenimiento y una de baja |
| Todas las copias prestadas | Pride and Prejudice, `BT-03-01` y `BT-03-02` | Stock total 2, disponible 0 |
| Sin ejemplares | Veinte mil leguas de viaje submarino / Mujercitas | Stock 0 |
| Préstamo abierto en plazo | Esmeralda, folio 3001, `BT-03-01` | En préstamo, cupo disponible |
| Devolución a tiempo | Esmeralda, folio 3002; Saúl, folio 3008 | Devuelto sin multa |
| Multa pagada | Esmeralda, folio 3003 | Tres días de retraso, $15 MXN pagados |
| Bloqueo vigente | Saúl, folio 3004, `BT-04-01` | Abierto desde antes del inicio del bloqueo; la revisión materializa una sanción |
| Devolución en vivo | Saúl, folio 3005, `BT-03-02` | Abierto vencido cinco días; devolver genera $25 MXN el día de la carga |
| Multa pendiente para cobrar | Saúl, folio 3006 | Cinco días de retraso, $25 MXN pendientes |
| Bloqueo concluido | Saúl, folio 3007 | Bloqueo histórico concluido y multa de $200 MXN pagada |
| Préstamo en vivo | Esmeralda, `BT-01-01` | Elegible y copia disponible |

1. Entra como `esme@bibliotech.com`. Muestra el catálogo, la paginación y la
   disponibilidad. Abre Mis préstamos y Mis sanciones para mostrar su cupo y
   la multa pagada.
2. Cambia a `saul@bibliotech.com`. Muestra sus préstamos vencidos, la multa
   pendiente, el bloqueo vigente y el concluido.
3. Entra como `kalt@bibliotech.com`. Muestra Gestión de libros, Inventario y
   el historial. Intenta prestar `BT-01-01` a Saúl y muestra el rechazo.
4. Cobra la multa del folio 3006 en Sanciones. Vuelve a comprobar la
   elegibilidad de Saúl: el adeudo inicial desapareció, el bloqueo persiste.
5. Registra `BT-01-01` para Esmeralda. Devuelve `BT-03-02` con el folio 3005
   y revisa la nueva multa y la copia liberada en el catálogo.
6. Vuelve a las cuentas de lector para contrastar cupo, saldo e historial.

Los históricos se cargan directamente en Circulación porque las operaciones
públicas fijan las fechas al día de la operación. Todos los préstamos tienen
un plazo de 30 días. El bloqueo concluido usa el intervalo del servicio.
El vigente lo genera el mismo proceso de revisión que usa las reglas
de Circulación. Compose no ejecuta un worker periódico. Se puede repetir:

```powershell
docker compose exec -T ms-circulacion python manage.py revisar_bloqueos
```

El ISBN de los otros 14 títulos es sintético, con dígito de control válido
y prefijo de demostración `97800000`. Solo se verificaron estas cuatro
ediciones con el editor:

- 1984, 9780451524935. [Signet](https://www.penguinrandomhouse.com/books/326569/1984-by-george-orwell-with-a-foreword-by-thomas-pynchon/9780451524935/)
- Pride and Prejudice, 9780141439518. [Penguin Classics](https://www.penguinrandomhouse.com/books/286387/pride-and-prejudice-by-jane-austen-edited-with-an-introduction-and-notes-by-vivien-jones-original-penguin-classics-introduction-by-tony-tanner-cover-by-coralie-bickford-smith/9780141439518/)
- Frankenstein, 9780141393391. [Penguin Classics](https://www.penguinrandomhouse.com/books/286385/frankenstein-by-mary-shelley-edited-with-an-introduction-and-notes-by-maurice-hindle-cover-illustration-by-coralie-bickford-smith/)
- The Great Gatsby, 9781101908297. [Penguin Random House](https://assets.penguinrandomhouse.com/book-resumes/FitzgeraldFScott_GreatGatsby.pdf#page=1)
