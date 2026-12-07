# ADR 0003 — Migraciones del esquema: SQL numerado y `PRAGMA user_version`

- **Estado:** Aceptado
- **Fecha:** 2026-12-06

## Contexto
- Hoy el esquema vive en un solo archivo, `db/schema.sql`, con `CREATE ... IF NOT EXISTS`. `scripts/crear_db.py` lo aplica entero cada vez.
- Ese enfoque solo **crea lo que falta**. Si una tabla ya existe y su definición cambia en `schema.sql` (una columna nueva, otro `CHECK` u otro `UNIQUE`), el cambio no llega a las bases existentes y no aparece ningún error.
- La base no guarda qué versión del esquema tiene, así que no se puede saber si está al día.
- Restricciones de ADR-0001 y ADR-0002:
  - Se usa `sqlite3` con SQL parametrizado escrito a mano, sin ORM.
  - Hay pocas dependencias.
  - Cada alumno ejecuta el sistema en su laptop, sin Docker.
  - Hay una sola base SQLite.
- El esquema usa características que complican los cambios: tablas `STRICT`, `CHECK` sin nombre y claves foráneas compuestas con `usuario_id`. En SQLite, `ALTER TABLE` no puede cambiar restricciones. Para cambiarlas hay que recrear la tabla.
- Hay datos personales en las bases de los usuarios: ninguna migración puede perderlos sin avisar.

## Decisión
- **Migraciones en archivos SQL numerados** dentro de `db/migraciones/`, con el nombre `NNNN_descripcion.sql` (por ejemplo `0002_agregar_nota_categoria.sql`). El número es correlativo, empieza en `0001` y no se salta ni se repite.
- **La versión de cada base se guarda en `PRAGMA user_version`**. Es un entero en la cabecera del archivo `.db` que vale `0` en una base nueva y no necesita tabla aparte. Después de aplicar la migración `NNNN`, la base queda con `user_version = NNNN`.
- **`0001_inicial.sql` es el `db/schema.sql` actual.** Conserva los `IF NOT EXISTS` para que una base creada antes de este ADR, que tiene las tablas pero `user_version = 0`, pase a la versión 1 sin errores ni cambios. Las migraciones siguientes no los necesitan.
- **Un solo ejecutor de migraciones** en `app/migraciones.py`. Lo usan `scripts/crear_db.py` y `app/db.py` al arrancar. Para cada base:
  1. Lee `user_version`. Si es **mayor** que la última migración conocida, termina con error: el código es más antiguo que la base.
  2. Aplica en orden cada migración con número mayor a `user_version`. Cada una corre en su propia transacción (`BEGIN IMMEDIATE ... COMMIT`) y en esa misma transacción fija `user_version`. Si algo falla, se revierte la migración completa y la base queda en la versión anterior.
  3. Antes de confirmar, ejecuta `PRAGMA foreign_key_check`. Si hay claves foráneas rotas, revierte la migración.
- **Los archivos de migración no llevan `BEGIN` ni `COMMIT`:** la transacción la maneja el ejecutor.
- **Una migración ya aplicada no se edita nunca.** Cualquier corrección va en una migración nueva.
- **Solo hacia adelante.** No hay `downgrade`: para deshacer un cambio se escribe otra migración, o se restaura una copia de la base.
- **Para cambiar restricciones** (`CHECK`, `UNIQUE`, claves foráneas, `STRICT`) se recrea la tabla a mano en el SQL de la migración:
  1. Crear `<tabla>_nueva` con la definición completa.
  2. Copiar los datos con `INSERT INTO ... SELECT`.
  3. Borrar la tabla vieja.
  4. Renombrar la nueva.
  5. Recrear los índices.

  En esta migración el ejecutor apaga `PRAGMA foreign_keys` **antes** de abrir la transacción, porque SQLite ignora ese pragma dentro de una, y lo vuelve a encender al terminar. La migración se marca con un comentario en su primera línea: `-- migracion: recrea-tablas`.
- **`db/schema.sql` deja de aplicarse.** Pasa a ser una foto de referencia del esquema final, para leerlo sin recorrer todas las migraciones. Una prueba verifica que coincide con el resultado de aplicar todas las migraciones.
- **Pruebas obligatorias** en `tests/`:
  - Aplicar todas las migraciones a una base vacía deja `user_version` igual al número de la última migración.
  - Ejecutar el ejecutor dos veces seguidas no cambia nada.
  - El esquema que resulta (`sqlite_schema`) es igual al de `db/schema.sql`.
  - Una base con `user_version` mayor que la última migración produce error.
  - Cada migración que transforma datos tiene una prueba: una base con datos en la versión N pasa a N+1 y conserva sus datos.
- **El comando no cambia:** `poetry run python scripts/crear_db.py` crea la base o la pone al día.

## Consecuencias
**(+)**
- No agrega dependencias. El ejecutor tiene unas 40 líneas de Python con `sqlite3`, en línea con ADR-0001.
- Todo el cambio de esquema es SQL a la vista. Un agente lo entiende leyendo el ejecutor y la carpeta de migraciones.
- Cada base sabe en qué versión está, y las bases existentes se ponen al día solas al ejecutar `crear_db.py` o al arrancar la API.
- Cada migración es atómica: si falla, la base queda en la versión anterior y no a medias.
- Recrear tablas a mano conserva siempre `STRICT`, los `CHECK` y las claves foráneas compuestas, y en la revisión se ve exactamente qué cambia.
- `db/schema.sql` sigue sirviendo para leer el esquema, y una prueba impide que se desincronice.

**(−)**
- Es código propio: el ejecutor, sus errores y sus pruebas los mantiene el equipo.
- No hay `downgrade` automático. Revertir exige escribir otra migración o restaurar una copia de la base.
- No hay autogeneración: cada migración se escribe a mano, y recrear una tabla requiere cuidado (columnas, índices, orden de las claves foráneas).
- Hay que actualizar `db/schema.sql` en el mismo cambio que agrega cada migración. La prueba de comparación lo detecta si se olvida.
- `PRAGMA user_version = N` no acepta parámetros `?`. Es la única sentencia que el ejecutor arma como texto, y es una excepción acotada a la regla de SQL parametrizado de `AGENTS.md`. `N` no viene de un usuario: sale del nombre del archivo y se valida como entero con `^\d{4}_` antes de usarlo.
- Dos personas que creen la misma migración `NNNN` en paralelo chocan. El conflicto aparece al integrar, por el nombre repetido, y se resuelve renumerando la que llegó después.
- Si se pasa a PostgreSQL, el SQL de SQLite habría que reescribirlo. En ese momento conviene reconsiderar Alembic.

## Alternativas consideradas
| Alternativa | Por qué no |
|---|---|
| **Alembic** | Necesita SQLAlchemy, una dependencia que no usaríamos para nada más porque el proyecto no tiene ORM (ADR-0001). Su autogeneración requiere modelos de SQLAlchemy, así que las migraciones se escribirían a mano igual. Su *batch mode* para SQLite recrea las tablas a partir de lo que lee de la base, y puede perder los `CHECK` sin nombre y `STRICT` sin avisar. Agrega `alembic.ini`, `env.py` y `downgrade` que hay que mantener. Se reconsidera si se pasa a PostgreSQL o si entra SQLAlchemy al proyecto. |
| **yoyo-migrations** | Usa archivos SQL sin ORM y trae registro de versiones y rollback. Aun así es una dependencia más para algo que se resuelve en unas 40 líneas, y guarda el registro en tablas propias en lugar de `user_version`. |
| **Mantener solo `schema.sql` con `IF NOT EXISTS`** | No aplica cambios a tablas existentes ni sabe en qué versión está la base. Los cambios se pierden sin ningún aviso. |
| **Tabla propia de versiones** (`schema_migraciones`) | Permite guardar fecha y nombre de cada migración, pero `user_version` ya resuelve lo que necesitamos sin crear una tabla más en el esquema. |
| **Borrar y recrear la base en cada cambio** | Destruye los datos de los usuarios. |
