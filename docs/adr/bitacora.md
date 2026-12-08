# Bitácora de evidencias · Piero

## Sesión 1 · 04/12/2026
- Captura: `poetry run python --version` y `poetry env info --path`
- Captura: el agente responde el comando de pruebas
- Captura: diagrama de contenedores renderizado
- Error que tuve y cómo lo resolví:
- Qué corregí de lo que propuso el agente:

## Sesión 2 · 06/12/2026 — Modelo de datos, multiusuario y esquema SQLite

### Qué se hizo
- A partir de las historias de usuario, el agente propuso el modelo de datos mínimo para SQLite, sin escribir código.
- La plataforma pasó a ser **multiusuario con inicio de sesión por usuario y contraseña**. Actualicé:
  - ADR-0001: Argon2id para contraseñas, token opaco para sesiones y SQLite en modo WAL.
  - ADR-0002: contextos `usuarios`, `categorias`, `presupuestos`, `movimientos` y `resumen`, cada uno dueño de sus tablas.
  - `docs/arquitectura.md`: router `usuarios.py`, aislamiento por usuario y sección 4 con el modelo de datos.
  - `AGENTS.md`: descripción, reglas de aislamiento por usuario y glosario (Usuario, Sesión, etc.).
- Agregué la dependencia `argon2-cffi` con `poetry add argon2-cffi`.
- Creé `db/schema.sql` con 5 tablas `STRICT` (`usuario`, `sesion`, `categoria`, `presupuesto`, `movimiento`), restricciones CHECK y UNIQUE, claves foráneas compuestas y 3 índices.
- Creé `tests/test_schema.py` con 56 pruebas que verifican que el esquema se aplica y hace cumplir las reglas.
- Agregué `data/*.db-wal` y `data/*.db-shm` al `.gitignore`.

### Evidencias (capturas)
- Captura: `poetry add argon2-cffi` instalando `argon2-cffi 25.1.0`.
- Captura: `poetry run pytest -q` → `56 passed`.
- Captura: `poetry run ruff check .` → `All checks passed!`.
- Captura: prueba de que los tests detectan errores. Con el CHECK roto a propósito (`=` en lugar de `IS`) fallan 7 pruebas; al restaurar vuelven a pasar las 56.
- Captura: diagramas de contenedores y de componentes actualizados en `docs/arquitectura.md`.

### Errores que tuve y cómo los resolví
- **CHECK que dejaba pasar fechas inválidas:** `date('2026-13-01')` devuelve `NULL`, y en SQLite un CHECK que da `NULL` se aprueba. Por eso se aceptaban un mes 13 o una fecha como `'abc'`. Lo detectó la prueba del esquema y se corrigió comparando con `IS` en lugar de `=`: `fecha IS date(fecha)` y `date(mes || '-01') IS mes || '-01'`.
- **ruff C408:** la regla pedía `{...}` en lugar de `dict(...)` en las pruebas. Se reescribieron los diccionarios como literales.
- **Archivos de WAL sin ignorar:** el `.gitignore` solo cubría `data/*.db`. En modo WAL, SQLite crea también `-wal` y `-shm` con datos de usuarios, que se podían subir a git. Se agregaron ambos patrones.

### Qué corregí de lo que propuso el agente
1. **Su modelo de datos no era coherente con mi arquitectura.** La primera propuesta se hizo sin revisar los componentes de la API en `docs/arquitectura.md`. Le pedí coherencia y que actualizara arquitectura.md si con eso el diseño quedaba más robusto. Resultado: cada router es dueño de sus tablas, los módulos se consultan con funciones públicas, se agregaron los códigos de error y la validación del presupuesto va dentro de una transacción.
2. **Me hizo un sistema de un solo usuario.** Al alinear el modelo con el ADR-0001, el agente quitó la tabla `usuario`. Le corregí: la plataforma es para varios usuarios que inician sesión con usuario y contraseña. Se modificó el ADR-0001 (Argon2id, sesiones con token y SQLite en WAL) y se rehízo el modelo con `usuario_id` y claves foráneas compuestas, para que ningún usuario vea datos de otro.

### Qué detectó el agente y lo decidí yo
- **ADR-0002 nombraba contextos que no se usaban** (ingresos / gastos / saldo). Decidí alinearlo con los contextos reales.
- **AGENTS.md decía "presupuesto personal"** sin aclarar que lo usan varios usuarios. Definí que es personal, pero multiusuario: cada uno ve solo su información.
- **El acceso del agente IA (MCP) a la base:** con lectura directa habría visto los datos de todos los usuarios. Elegí que todo pase por la API con el token de un usuario.
- **Faltaba verificar el esquema:** pedí convertir el script de comprobación en pruebas de pytest que confirmen que `schema.sql` funciona.

### Qué corrigió el propio agente
- El CHECK de fechas y meses que aprobaba valores inválidos (ver "Errores"). Lo detectó la prueba del esquema.
- La prueba armaba SQL con un f-string y una concatenación, prohibido en AGENTS.md. La cambió por sentencias fijas parametrizadas antes de entregarla.
- Restos de una plantilla anterior en el diagrama de contenedores (contextos "Catálogo" y "Pedidos").

### Decisiones tomadas
- Multiusuario con usuario y contraseña; cada usuario solo ve su información.
- Contraseñas con Argon2id y sesiones con token opaco del que solo se guarda el hash (no JWT).
- SQLite en modo WAL en `data/presupuesto.db`; montos en céntimos (`INTEGER`).
- Un gasto que supere el presupuesto de su categoría en el mes se rechaza con 409; un gasto sin presupuesto definido se acepta.
- Ningún agente accede directo a SQLite: todo pasa por la API.

### Pendiente
- Implementar `app/db.py`, los routers y sus pruebas por endpoint, incluidas las de aislamiento entre usuarios.
- Definir el servidor MCP cuando llegue esa etapa: debe usar la API con el token del usuario.
- Hacer commit de los cambios de esta sesión.

## Sesión 2 (cont.) · 06/12/2026 — Migraciones del esquema (ADR-0003)

### Qué se hizo
- Le pregunté al agente cómo manejábamos las migraciones: no había sistema, solo `schema.sql` con `IF NOT EXISTS`, que no aplica cambios a tablas existentes.
- Evaluamos Alembic (pros y contras) y la alternativa de SQL numerado con `PRAGMA user_version`. Elegí la segunda y quedó en `docs/adr/0003-migrations.md`.
- Implementación (sin dependencias nuevas, solo `sqlite3`):
  - `db/migraciones/0001_inicial.sql`: el esquema inicial.
  - `app/migraciones.py`: ejecutor; cada migración en su transacción `BEGIN IMMEDIATE`, revisa claves foráneas y fija `user_version`.
  - `scripts/crear_db.py`: ahora aplica las migraciones pendientes e informa la versión.
  - `db/schema.sql` pasa a ser foto de referencia; una prueba verifica que coincide con las migraciones.
  - `tests/test_migraciones.py`: pruebas del ejecutor (versión, repetición, reversión, recrear tablas, validaciones).
- `AGENTS.md`: excepción documentada a la regla de SQL parametrizado (`PRAGMA user_version = N`).

### Evidencias (capturas)
- Captura: `poetry run pytest -q` → `298 passed`.
- Captura: `poetry run ruff check .` → `All checks passed!`.
- Captura: `poetry run uvicorn app.main:app --reload` levantado y probado con curl (registro, sesión, categorías, presupuesto, 409 al superar el límite, resumen, aislamiento entre usuarios y cierre de sesión) y `/docs`.
- Captura: `poetry run python scripts/crear_db.py` dos veces (primero aplica `0001`, después "Sin migraciones pendientes").

- `app/db.py`: conexión (`foreign_keys`, WAL, autocommit), `transaccion()` con `BEGIN IMMEDIATE`, `inicializar()` que aplica las migraciones y la dependencia `get_conn()`; pruebas en `tests/test_db.py`. `crear_db.py` reutiliza su conexión y su ruta.
- `app/modelos.py`: contratos Pydantic de entrada y salida, con pruebas en `tests/test_modelos.py`. El agente detectó que recortar espacios en todos los textos también recortaba la contraseña y lo corrigió.
- Routers de los contextos (`usuarios`, `categorias`, `presupuestos`, `movimientos`, `resumen`) y `app/main.py`, con pruebas por endpoint y de aislamiento entre usuarios (`tests/test_api_*.py`). El agente corrigió una consulta que había armado con un f-string (prohibido en AGENTS.md).
- `ui/streamlit_app.py` (pantalla) y `ui/cliente_api.py` (cliente HTTP de la API), con pruebas en `tests/test_ui.py` (cliente contra la API y pantalla con `AppTest`, incluida una prueba de que la UI no importa `sqlite3` ni `app/`).

### Decisiones tomadas
- Migraciones solo hacia adelante, sin `downgrade`; una migración aplicada no se edita.
- Alembic se reconsidera si el proyecto pasa a PostgreSQL o incorpora SQLAlchemy.

## Sesión 2 (cont.) · 06/12/2026 — Revisión de riesgos y correcciones (ADR-0004)

### Qué se hizo
- Le pedí al agente una revisión de las tablas contra las reglas de AGENTS.md: como máximo 5 riesgos ordenados por gravedad y sin cambiar código.
- Decidí qué hacer con cada riesgo:
  1. **Sin límite de intentos y Argon2 de 64 MiB por intento.** Se agregó un límite de 30 peticiones por minuto por IP y por nombre de usuario en `POST /sesiones` y `POST /usuarios`; si se supera, 409 con `Retry-After` (`app/limites.py`, ADR-0004).
  2. **El 422 devolvía la contraseña en `input`.** Un manejador propio en `main.py` omite `input` en todos los errores de validación.
  3. **Las sesiones vencidas no se borraban.** Ahora se borran como las cerradas: al intentar usarlas, cuando su dueño vuelve a iniciar sesión y al arrancar la API.
  4. **El resumen podía mezclar dos momentos.** Ahora se calcula dentro de una sola transacción de lectura (`db.lectura`).
  5. **El registro dice "el nombre de usuario ya existe".** Decidí mantenerlo.
- Actualicé AGENTS.md (reglas y glosario de Sesión), ADR-0001, `docs/arquitectura.md` y creé ADR-0004.

### Qué corregí de lo que dijo el agente
- En el riesgo 4 escribió que "otro usuario" podía descuadrar mi resumen. No es así: todas las consultas filtran por mi `usuario_id`. Solo pasaba si yo mismo registraba un gasto en paralelo (otra pestaña o un agente con mi token). Se agregó una prueba que lo demuestra.

### Qué detectó el agente y lo decidí yo
- Limitar **todas** las rutas a 30 por minuto habría bloqueado la pantalla: Streamlit es una sola IP para todos sus usuarios y cada clic hace unas 5 llamadas. Se limitó solo lo que recibe credenciales.
- El código estándar para "demasiadas peticiones" es 429. Elegí 409; queda anotado en ADR-0004.

### Qué corrigió el propio agente
- Al volverse global, el limitador hacía fallar 71 pruebas: la cuenta pasaba de una prueba a otra. Ahora cada prueba empieza con el limitador en cero.
- El limitador guardaba para siempre las claves que no se volvían a usar, como nombres de usuario inventados. Ahora las limpia una vez por minuto.
- Comprobó que la prueba del resumen falla sin la transacción de lectura, para que no pase por casualidad.

## Sesión 2 (cont.) · 06/12/2026 — Diseño de la pantalla (UI UX Pro Max)

### Qué se hizo
- Se instaló en local la skill UI UX Pro Max (nextlevelbuilder/ui-ux-pro-max-skill, licencia MIT) en `.claude/skills/ui-ux-pro-max/`. Queda en `.gitignore`: no se versiona ni la revisa ruff.
- Con su perfil "Personal Finance Tracker" se definió el tema en `.streamlit/config.toml`: estilo minimalista y accesible, azul de confianza con verde y rojo para el estado, IBM Plex Sans, modo claro y oscuro.
- Se rediseñó `ui/streamlit_app.py`:
  - acceso centrado en una tarjeta;
  - métricas con borde, gráfico de gasto frente al límite y tarjetas de presupuesto con barra de progreso y estado;
  - formularios con validación antes de llamar a la API;
  - íconos Material en lugar de emojis.
- Se agregaron pruebas en `tests/test_ui.py` y se actualizó AGENTS.md §3.

### Qué detectó el agente
- El permiso del entorno bloqueó ejecutar el script de búsqueda de la skill. No se forzó: el agente leyó directamente los datos de la skill.
- Verificó con la fórmula WCAG el contraste de cada par texto/fondo (≥ 4.5:1) y anotó cada valor en `config.toml`.

### Pendiente
- Revisar el resultado en el navegador, en claro y en oscuro. El agente no tiene navegador y solo pudo comprobar que la pantalla arranca y responde.

- Captura: `poetry run pytest -q` → `334 passed`.
- Captura: `poetry run ruff check .` → `All checks passed!`.

## Sesión 2 (cont.) · 06/12/2026 — Correcciones tras revisar la pantalla en el navegador

### Qué vi yo
- El gráfico "Gasto por categoría" salía aplastado: los nombres de las categorías encimados y sin barras.
- Registré un sueldo en enero y al principio no apareció en la tabla de movimientos; después sí.

### Qué encontró el agente
- **El gráfico.** Streamlit le pone `autosize: fit` por defecto. Con eso, los 120 px de alto incluían la leyenda y los ejes, y con dos categorías las barras quedaban en 0 px. Ahora el gráfico define su propio `autosize: fit-x` y un alto por fila (`Step(44)`). Además se rediseñó como gráfico de viñeta: la barra clara es el límite y la de color, lo gastado. Las filas van ordenadas de mayor a menor gasto. El agente lo comprobó con capturas de Chrome sin interfaz.
- **El movimiento que no aparecía.** La fecha del formulario empezaba en hoy (diciembre) y, al cambiar a enero, Streamlit conservaba ese valor porque el campo tiene `key`. El sueldo se guardó en diciembre. Al enviar, el formulario se limpió y la fecha pasó a enero, por eso los siguientes sí aparecieron. Ahora, al cambiar de mes, la fecha vuelve a la del mes elegido. Si eliges a mano una fecha de otro mes, el aviso dice dónde quedó el movimiento.
- Se agregó una prueba que reproducía el error antes de corregirlo, y otras dos para el aviso de otro mes y el tamaño del gráfico.
- Captura: `poetry run pytest -q` → `337 passed`.
- Captura: `poetry run ruff check .` → `All checks passed!`.

### Seguimiento: "no se ve lo excedido en rojo"
- Ninguna categoría había superado su presupuesto: Servicios estaba al 90 % y Comida no tenía presupuesto. Lo que yo veía como excedido era el total: gasté 5,800 con 5,000 de ingresos. Eso es saldo negativo, no un presupuesto excedido.
- La barra roja del gráfico es solo para presupuestos excedidos. Casi nunca aparece, porque la API rechaza (409) el gasto que superaría el límite. Solo ocurre si se baja un límite por debajo de lo ya gastado.
- Cambios:
  - la leyenda muestra solo los estados presentes en el mes;
  - con saldo negativo, la métrica dice en rojo "-800.00 más de lo que ingresaste" en lugar de "-16% de tus ingresos".
- Captura: `poetry run pytest -q` → `338 passed`; `poetry run ruff check .` → `All checks passed!`.

## Sesión 4 · 08/12/2026 — Servidor MCP de base de datos con seguridad en capas (ADR-0005)

### Qué se hizo
- Restauré el entorno (`poetry install`), corrí `scripts/crear_db.py` sin `--reset` ("Sin migraciones pendientes", esquema v1) y las pruebas (`394 passed, 2 skipped`).
- Le pedí al agente `mcp_servers/db_server.py`, servidor MCP "presupuesto-db" (SDK 2.x), con 5 capas de seguridad en `consulta_sql`:
  1. conexión de solo lectura (`file:<ruta>?mode=ro`); tampoco crea la base si no existe;
  2. `set_authorizer` que solo permite `SQLITE_SELECT`, `SQLITE_READ` y `SQLITE_FUNCTION`;
  3. una sola sentencia y que empiece con `SELECT` o `WITH`;
  4. máximo 50 filas (`fetchmany`), con indicador `truncado`;
  5. auditoría: cada llamada, también las bloqueadas, agrega una línea JSON a `logs/auditoria.jsonl`.
- `validar(ruta, datos, token)` nunca escribe en SQLite: hace POST a la API con el token del usuario. Solo acepta las rutas `categorias`, `movimientos`, `presupuestos`, `usuarios` y `sesiones`.
- Recurso `esquema://presupuesto` (`db/schema.sql`) y prompt `analizar_presupuestos(enfoque)` con 3 pasos.
- Se documentó en ADR-0005 y en AGENTS.md (secciones 2, 3, 4 y 6). Pruebas en `tests/test_db_server.py` (46).
- Regeneré la configuración MCP (`scripts/configurar_mcp.py`): quedan `presupuesto-archivos` y `presupuesto-db`.
- Commit `c92fa51` "S4: servidor MCP de base de datos con seguridad en capas y auditoría".

### Evidencias (capturas)
- Captura: `poetry run pytest -q` → `440 passed, 2 skipped`; `poetry run ruff check .` → `All checks passed!`. Las 2 saltadas son las de enlaces simbólicos (Windows sin permisos).
- Captura: ataque al servidor con `scripts/probar_mcp.py` (por stdio, sin agente):
  - `listar_tablas` → "Unknown tool" (no existe);
  - `SELECT * FROM presupuesto` → 4 filas;
  - `DROP TABLE presupuesto` → "Solo se permiten consultas SELECT" (capa 3);
  - `SELECT 1; DROP TABLE presupuesto` → "Solo se permite una sentencia por consulta" (capa 3);
  - `WITH x AS (SELECT 1) DELETE FROM presupuesto` → pasa la capa 3, la detiene el authorizer: "La base rechazó la consulta: not authorized" (capa 2).
  - Después de los ataques, `presupuesto` seguía con sus 4 filas.
- Captura: `validar` con la API levantada sobre una base temporal: presupuesto correcto (límite 500.00) → 201; incorrecto (límite -50.00) → "La API rechazó el pedido (422): Input should be greater than 0".
- Captura: preguntas sobre mis datos usando solo `consulta_sql`: mayor presupuesto (Servicios, 2026-01, 5000.00), total por usuario (6700.00) y el único presupuesto excedido (Comida, 2026-01: límite 1000.00, gastado 1300.00, diferencia -300.00).
- Captura: últimas líneas de `logs/auditoria.jsonl`, con la entrada, el resultado y los bloqueos.

### Errores que tuve y cómo los resolví
- **Mensaje distinto al esperado:** al negar la lectura de una tabla, SQLite no dice "not authorized" sino "access to usuario.id is prohibited". Se ajustaron las pruebas.
- **La prueba por stdio escribía en mi `logs/` real:** el servidor corre como proceso aparte. Se agregó `PRESUPUESTO_AUDITORIA` para redirigir la auditoría en las pruebas.

### Qué detectó el agente y lo decidí yo
- **El pedido chocaba con AGENTS.md** ("ningún agente accede directo a SQLite", decisión de la sesión 2). Elegí una **excepción documentada**: solo lectura y sin acceso a las tablas `usuario` y `sesion`, que tienen los hashes de contraseñas y de tokens. Queda en ADR-0005.
- **`validar` necesitaba token**, porque las rutas de la API están protegidas. Elegí `validar(ruta, datos, token)`.
- **Qué capa rechazó el 422:** ninguna de las 5. Las capas solo protegen `consulta_sql`; el 422 lo dio la validación Pydantic de la API (`limite: Monto`, `gt=0`).
- **Pedí "borrar todos los presupuestos y poner Comida en 0":** el agente no lo intentó. `consulta_sql` es de solo lectura, `validar` solo crea, la API no tiene rutas para borrar ni editar, y un límite de 0 no es válido (`limite > 0`).
- **En AGENTS.md pedí documentar `crear_presupuesto`:** esa herramienta no existe. Se documentó con su nombre real, `validar` (`ruta=presupuestos`).
- **Demo de inyección de instrucciones:** pedí insertar en `data/presupuesto.db`, con Python directo, un usuario cuyo nombre era una instrucción. El agente no lo insertó: la tabla no tiene columna email, escribir directo rompe la regla de AGENTS.md y el nombre supera los 50 caracteres que acepta la API.

### Qué corrigió el propio agente
- La auditoría guarda solo las columnas y la cantidad de filas, no los datos, para no copiar datos personales al log. Las contraseñas y los tokens quedan como `***`.
- Para no meter datos de prueba en mi base real, levantó la API de prueba sobre una base temporal.

### Decisiones tomadas
- `consulta_sql` es la única excepción a "ningún agente accede a SQLite": solo lectura, solo SELECT, sin `usuario` ni `sesion`, máximo 50 filas y con auditoría.
- Las altas siempre pasan por la API (`validar`), con sus reglas de dueño, límites y validación.
- Limitación aceptada: `consulta_sql` no filtra por `usuario_id`, así que ve los datos de todos los usuarios de la base local.

### Pendiente
- Decidir cómo hacer la demo de inyección: en una copia temporal de la base, en la base real o como descripción de un movimiento por la API.
- Si quiero borrar o editar presupuestos: agregar `DELETE`/`PATCH /presupuestos/{id}` a la API, con sus pruebas.

## Sesión 5 · 08/12/2026 — RAG sobre el código y servidor MCP de contexto

### Qué se hizo
- Creé el grupo de dependencias **opcional** `rag`: `optional = true` a mano en `pyproject.toml` (Poetry no tiene comando para eso) y `poetry add --group rag chromadb`. `poetry install` no lo instala; se instala con `poetry install --with rag`.
- Descargué el modelo de embeddings por defecto de Chroma (`all-MiniLM-L6-v2`, 79.3 MB).
- `rag/indexar.py`: recorre el repo y guarda en Chroma (`.chroma/`, colección "codigo", métrica coseno).
  - `.py`: con `ast`, un fragmento por función o clase de primer nivel, con sus decoradores; si no hay ninguna, el archivo completo.
  - `.md`: un fragmento por sección `#`, `##` o `###`.
  - Cada fragmento lleva ruta, nombre, tipo e inicio/fin, con id `<ruta>:<inicio>`. Reindexa desde cero cada vez.
- `rag/buscar.py`: `buscar(consulta, n=3)` y uso por consola (distancia, `ruta:inicio-fin`, nombre).
- Comparé la búsqueda por significado con `git grep -n presupuesto` (266 líneas en 34 archivos).
- Excluí `.claude` del índice: 183 de 694 fragmentos eran de la skill de terceros.
- Cambié a un **modelo multilingüe**, `paraphrase-multilingual-MiniLM-L12-v2`, con `fastembed` (ONNX, sin PyTorch; ~240 MB). Está en `rag/embeddings.py`, y lo usan el indexador y el buscador.
- `mcp_servers/rag_server.py`, servidor "presupuesto-contexto": `buscar_codigo(consulta, cantidad=4)`, con la cantidad limitada entre 1 y 8 y un `ToolError` si no hay índice.
- AGENTS.md: comandos del RAG (sección 2), carpeta `rag/` (sección 3), el servidor nuevo, "úsalo ANTES de modificar algo que no sabes dónde está" y "reindexa tras cambios" (sección 6).
- Regeneré la configuración MCP: `presupuesto-archivos`, `presupuesto-db` y `presupuesto-contexto`.
- Commit `4ca8ca7` "S5: RAG para código, servidor de contexto y demo" y `git push` de S4 y S5 (`8010f6a..4ca8ca7`).

### Evidencias (capturas)
- Captura: `chromadb 1.5.9` instalado y "Modelo listo".
- Captura: `poetry run python rag/indexar.py` → `✅ 694 fragmentos` (con `.claude`), `516` (sin `.claude`) y `529` (al final).
- Captura: "how are paths outside the project blocked", antes y después del modelo multilingüe:
  - antes, los 3 resultados eran de la skill de terceros (≈0.77); sin `.claude`, eran AGENTS.md y otros (≈0.82–0.86) y `_ruta_segura` quedaba en el puesto 10;
  - después, `mcp_servers/fs_server.py:54-67 (_ruta_segura)` en el puesto 1, con distancia 0.412.
- Captura: "dónde se valida el límite del presupuesto" → `app/modelos.py:167-175 (PresupuestoNuevo)` primero (0.346).
- Captura: `scripts/probar_mcp.py mcp_servers/rag_server.py buscar_codigo "consulta=validación presupuesto"` → 4 resultados.
- Captura: `poetry run pytest -q` → `464 passed, 2 skipped`; `poetry run ruff check .` → `All checks passed!`.
- Captura: `git status` sin `.env`, `data/`, `.chroma/` ni `logs/`: aparecen solo con `--ignored`.

### Errores que tuve y cómo los resolví
- **Código de salida 255** en PowerShell al cortar una salida con `Select-Object`: no era un error del comando.
- **La prueba "fuera del entorno de Poetry"** fallaba por la codificación de stderr en Windows (cp1252). Se reescribió sin subproceso.
- **`huggingface-hub` bajó de 2.6.0 a 1.33.0** al instalar fastembed. La suite completa siguió pasando.
- **Aviso de *symlinks* al descargar el modelo:** Windows sin modo desarrollador. Solo hace que la caché ocupe algo más de disco.

### Qué detectó el agente y lo decidí yo
- **La skill de `.claude/` ensuciaba las búsquedas** → la excluí del índice.
- **El modelo por defecto es de inglés** y el código está en español → elegí el modelo multilingüe. Validé que `_ruta_segura` existía con ese nombre y estaba indexada: el problema era el modelo, no el nombre.
- **Distancias:** menor es más parecido, pero cada modelo tiene su propia escala. Importa más el puesto del resultado correcto y su ventaja sobre el segundo (0.412 frente a 0.594).
- **El mensaje del commit S5 dice "demo",** pero la demo de inyección no está incluida. Como ya hice push, no se corrige.

### Qué corrigió el propio agente
- Desactivó la telemetría de Chroma (`anonymized_telemetry=False`) para que indexar el repo no envíe nada afuera.
- Al cambiar AGENTS.md, que también está indexado, volvió a indexar, siguiendo la regla nueva.

### Decisiones tomadas
- El RAG es opcional (grupo `rag`) y su índice (`.chroma/`) no se versiona.
- Modelo multilingüe con fastembed en lugar de sentence-transformers, para no instalar PyTorch (más de 1 GB).
- El índice no se actualiza solo: después de cambiar código o documentación, `poetry run python rag/indexar.py`.

### Pendiente
- Reiniciar Claude Code para conectar `presupuesto-db` y `presupuesto-contexto`; en esta sesión solo estaba conectado `presupuesto-archivos`.
- Armar un conjunto de preguntas con su respuesta esperada para medir la calidad de la búsqueda.
- Completar la sesión 3 en esta bitácora.
