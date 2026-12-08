# AGENTS.md — Presupuesto-DMC

## 1. Qué es el sistema
Sistema de presupuesto personal que usan varios usuarios: cada uno inicia sesión con usuario y contraseña
y solo ve y modifica su propia información (categorías, presupuestos, movimientos y saldo).
Registra ingresos, gastos por categoría y calcula el saldo del mes.
API en FastAPI, pantalla en Streamlit y base SQLite (`data/presupuesto.db`, modo WAL); dependencias gestionadas
con Poetry (package-mode = false). Diseño completo: `docs/arquitectura.md`; esquema: `db/schema.sql`
(foto de referencia; la base se construye con `db/migraciones/`, ADR-0003).

## 2. Comandos (siempre vía Poetry)
- Instalar dependencias: `poetry install`
- Instalar también el RAG (grupo opcional `rag`, con `chromadb` y `fastembed`; `poetry install` solo no lo instala):
  `poetry install --with rag`. Para agregarle paquetes: `poetry add --group rag <paquete>`.
- Indexar el código y la documentación en Chroma (`.chroma/`, colección "codigo"; requiere `--with rag`):
  `poetry run python rag/indexar.py`. Reindexa todo desde cero cada vez. La primera vez descarga el modelo de
  embeddings multilingüe (`paraphrase-multilingual-MiniLM-L12-v2`, ~240 MB) a `~/.cache/fastembed`.
  Si cambias el modelo (`rag/embeddings.py`), vuelve a indexar: un índice solo se consulta con su mismo modelo.
- Buscar por significado en ese índice: `poetry run python rag/buscar.py <pregunta>` (3 resultados: distancia,
  ruta:inicio-fin y nombre; menor distancia = más parecido). Desde código: `rag.buscar.buscar(consulta, n)`.
- Ejecutar pruebas: `poetry run pytest -q`
- Revisar estilo: `poetry run ruff check .`
- Activar los hooks de git (una vez por clon): `poetry run pre-commit install`
- Ejecutar los hooks sobre todo el repo: `poetry run pre-commit run --all-files`
- Crear o actualizar la base (`data/presupuesto.db`, o `$PRESUPUESTO_DB`): `poetry run python scripts/crear_db.py`
  (otra ruta: `--ruta <archivo.db>`). Aplica solo las migraciones pendientes; es seguro repetirlo: no borra datos.
- Levantar la API en desarrollo: `poetry run uvicorn app.main:app --reload`
  (http://127.0.0.1:8000, documentación en `/docs`). Al arrancar aplica las migraciones pendientes a la base
  de `$PRESUPUESTO_DB` (por defecto `data/presupuesto.db`). Para probar sin tocar datos reales, apunta
  `PRESUPUESTO_DB` a un archivo temporal.
- Levantar la pantalla (con la API ya levantada, en otra terminal): `poetry run streamlit run ui/streamlit_app.py`
  (http://localhost:8501). Usa la API de `$PRESUPUESTO_API_URL` (por defecto http://127.0.0.1:8000).
- Servidor MCP de archivos (solo lectura): `poetry run python mcp_servers/fs_server.py` (stdio, lo lanza el cliente
  MCP) o `poetry run python mcp_servers/fs_server.py --http` (http://127.0.0.1:8765/mcp). Raíz: el repo, o `$FS_RAIZ`.
- Servidor MCP de consultas (solo stdio): `poetry run python mcp_servers/db_server.py`. Lee `$PRESUPUESTO_DB`
  (por defecto `data/presupuesto.db`); `validar` usa la API de `$PRESUPUESTO_API` (por defecto http://127.0.0.1:8000);
  audita en `$PRESUPUESTO_AUDITORIA` (por defecto `logs/auditoria.jsonl`).
- Servidor MCP de búsqueda en el código (solo stdio; requiere `--with rag` y el índice de `rag/indexar.py`):
  `poetry run python mcp_servers/rag_server.py`.
- Probar un servidor MCP sin agente: `poetry run python scripts/probar_mcp.py <servidor> [herramienta] [clave=valor ...]`
  (`<servidor>`: un `.py`, que se lanza por stdio, o una URL `http://...`). Ej.: `... mcp_servers/fs_server.py leer_archivo ruta=AGENTS.md`.
- Generar la configuración MCP de los agentes: `poetry run python scripts/configurar_mcp.py`. Escribe `.mcp.json`
  (Claude Code), `.agents/mcp_config.json` (Antigravity), `.gemini/settings.json` (Gemini CLI) y `.codex/config.toml`
  (Codex) con los servidores de `mcp_servers/` que existan. Llevan rutas absolutas de tu máquina: están en `.gitignore`.

## 3. Arquitectura
- `app/`      — código de la API FastAPI y la lógica de dominio.
- `ui/`       — pantalla Streamlit (`streamlit_app.py`) y su cliente HTTP (`cliente_api.py`). Solo habla con la
  API: nunca importa `sqlite3` ni `app/` (lo verifica `tests/test_ui.py`).
- `.streamlit/config.toml` — tema de la pantalla (colores claro/oscuro, tipografía IBM Plex Sans). Cada par
  texto/fondo cumple contraste WCAG ≥ 4.5:1; si cambias un color, vuelve a verificarlo.
  Íconos solo Material (`:material/...:`), sin emojis.
- `.claude/skills/ui-ux-pro-max/` — skill de diseño de terceros (UI UX Pro Max, MIT), instalada en local;
  está en `.gitignore`, no se versiona ni la revisa ruff.
- `mcp_servers/` — servidores MCP (SDK 2.x). `fs_server.py` ("presupuesto-archivos"): `listar_archivos` y
  `leer_archivo`, solo dentro del repo y nunca en `.env`, `.git`, `.venv`, `data`, `.chroma`, `logs` ni `__pycache__`
  (texto UTF-8, máx. 100 000 bytes). En un servidor MCP stdout es el canal del protocolo: nunca `print()`,
  el registro va a stderr. Pruebas en `tests/test_fs_server.py`.
  `db_server.py` ("presupuesto-db", ADR-0005): `consulta_sql` (solo lectura, 5 capas de seguridad) y `validar`
  (POST a la API, nunca escribe en SQLite). Pruebas en `tests/test_db_server.py`.
  `rag_server.py` ("presupuesto-contexto"): `buscar_codigo`, que reutiliza `rag/buscar.py`.
  Pruebas en `tests/test_rag_server.py`.
- `rag/`      — RAG sobre el repo (grupo opcional `rag`). `indexar.py` fragmenta los `.py` (una función o clase de
  primer nivel por fragmento, con ast) y los `.md` (una sección #, ## o ### por fragmento) y los guarda en Chroma
  (`.chroma/`, colección "codigo", coseno, sin telemetría), con el modelo multilingüe de `embeddings.py`
  (fastembed/ONNX, sin PyTorch: preguntas en inglés encuentran código en español). No indexa `.venv`, `.git`, `data`, `.chroma`, `logs`,
  `__pycache__`, `.pytest_cache`, `.ruff_cache` ni `.claude`. `buscar.py` consulta ese índice.
  Pruebas en `tests/test_rag_indexar.py`.
- `tests/`    — pruebas con pytest; una o más por cada endpoint.
- `scripts/`  — scripts de utilidad (inicialización, carga de datos). `crear_db.py` aplica las migraciones.
- `db/`       — `migraciones/NNNN_descripcion.sql` (la fuente del esquema) y `schema.sql` (foto de referencia).
  Ejecutor: `app/migraciones.py`. Reglas en ADR-0003: una migración aplicada no se edita, no lleva
  `BEGIN`/`COMMIT`/`PRAGMA user_version`, y `schema.sql` se actualiza en el mismo cambio.
- `docs/adr/` — registros de decisiones de arquitectura (ADR), uno por decisión.

## 4. Reglas
- Agrega dependencias solo con `poetry add <paquete>` (o `poetry add --group dev <paquete>`).
  Nunca edites a mano `pyproject.toml` ni `poetry.lock` para añadirlas, y no uses `pip install`.
- **MCP: el SDK es la serie 2.x** (`"mcp[cli]>=2.3,<3"`). El servidor se crea con `from mcp.server import MCPServer`.
  No uses `mcp.server.fastmcp` ni `FastMCP`: son de la 1.x y en la 2.x no existen (el import falla). Los ejemplos
  y tutoriales con `FastMCP` son de la 1.x: no los copies, y no bajes la versión a `mcp<2` para que funcionen.
- Todo se ejecuta dentro del entorno de Poetry (`.venv` del proyecto): pruebas, ruff y scripts. Un script de
  `scripts/` se ejecuta solo con `poetry run python scripts/<nombre>.py`, nunca con el `python` del sistema.
  Cada script verifica al iniciar que corre en ese entorno y, si no, termina con error indicando el comando
  correcto. Su comando se documenta en la sección 2 antes de usarlo.
- Todo SQL va parametrizado (`?` o parámetros con nombre). Nunca armes consultas con f-strings,
  `%` ni concatenación de strings.
  **Única excepción:** `PRAGMA user_version = N` en `app/migraciones.py` (ADR-0003). PRAGMA no acepta `?`;
  `N` sale del nombre del archivo de migración y se valida como entero, nunca viene de un usuario.
  No extiendas esta excepción a otras sentencias.
- Cada endpoint nuevo o modificado debe tener su prueba en `tests/`, y debe pasar
  `poetry run pytest -q` antes de dar el cambio por terminado.
- Antes de cada commit, pre-commit ejecuta ruff (`.pre-commit-config.yaml`). Si falla, corrige el código
  y vuelve a intentar; nunca uses `git commit --no-verify` ni desactives el hook. Ejecuta
  `poetry run ruff check .` antes de dar un cambio por terminado.
- Toda consulta sobre datos de usuario filtra por `usuario_id` del usuario autenticado. Cada endpoint protegido
  necesita una prueba que demuestre que un usuario no ve ni modifica datos de otro.
  **Única excepción:** al arrancar, `main.py` borra las sesiones vencidas de todos los usuarios
  (`usuarios.purgar_sesiones_vencidas`); es mantenimiento y no devuelve datos.
- Nunca guardes ni registres en logs contraseñas ni tokens en texto plano: solo su hash. Tampoco los devuelvas en
  respuestas de error: el manejador de 422 de `main.py` omite el campo `input` (lo recibido).
- Las rutas que reciben credenciales (`POST /sesiones`, `POST /usuarios`) aceptan como máximo 30 peticiones por
  minuto por IP y por nombre de usuario; si se supera, responden 409 con `Retry-After` (ADR-0004).
  Una ruta nueva que reciba contraseñas debe usar el mismo límite.
- No leas, no abras ni muestres `.env` ni el contenido de `data/`. Contienen secretos y datos personales.
  Ningún agente accede directo a SQLite: los datos de un usuario solo se consultan vía la API, con su token.
  **Única excepción:** `consulta_sql` del servidor MCP "presupuesto-db" (ADR-0005). Solo lectura (`mode=ro`),
  solo SELECT, sin acceso a las tablas `usuario` ni `sesion`, máximo 50 filas y auditoría en `logs/auditoria.jsonl`.
  No lo debilites (escrituras, más tablas, otra conexión) ni extiendas la excepción a otro código.
- No inventes comandos: usa solo los de la sección 2 hasta que se documenten otros aquí.

## 5. Glosario
- **Usuario:** persona que usa el sistema con su nombre de usuario (único, sin distinguir mayúsculas) y contraseña
  (guardada como hash Argon2id). Es dueño de todos sus datos; nadie más los ve. Sin estados.
- **Sesión:** acceso de un usuario tras iniciar sesión, identificado por un token que se envía en
  `Authorization: Bearer`; se guarda solo su hash. Estados: `vigente` → `vencida` o `cerrada`.
  Dura 24 h. Una sesión cerrada o vencida se borra: al cerrar sesión, al intentar usarla vencida, cuando su dueño
  inicia sesión de nuevo y al arrancar la API.
- **Movimiento:** ingreso o gasto de un usuario, con fecha, monto (> 0, guardado en céntimos), categoría y descripción
  opcional. Tipo: `ingreso` | `gasto`, igual al de su categoría. Estados: `registrado` → `anulado`
  (un anulado no cuenta para el saldo ni el consumo).
- **Categoría:** grupo de un usuario que clasifica sus movimientos; es de un solo tipo (`ingreso` | `gasto`).
  Estados: `activa` | `inactiva` (una inactiva no acepta movimientos nuevos).
- **Presupuesto mensual:** límite de gasto de un usuario para una categoría de gasto en un mes (`YYYY-MM`); hay uno
  como máximo por usuario, categoría y mes. Estados: `abierto` → `cerrado` (cerrado no se edita).
- **Consumo del presupuesto:** gasto registrado del mes en la categoría frente a su límite. Se calcula, no se guarda.
  Estados: `dentro_del_limite` | `excedido`. Un gasto nuevo que superaría el límite se rechaza (409), así que
  `excedido` solo ocurre si se reduce el límite de un presupuesto abierto por debajo de lo ya gastado.
- **Saldo del mes:** ingresos − gastos registrados de un usuario en el mes. Sin estados; se calcula, no se guarda.

## 6. Herramientas MCP
- **presupuesto-archivos** (`mcp_servers/fs_server.py`): servidor de solo lectura con `listar_archivos` y `leer_archivo`,
  limitado al repo; nunca accede a `.env`, `.git`, `.venv`, `data`, `.chroma`, `logs` ni `__pycache__`.
- **presupuesto-db** (`mcp_servers/db_server.py`, ADR-0005):
  - Esquema en el recurso `esquema://presupuesto` (`db/schema.sql`): léelo antes de consultar.
  - `consulta_sql(sql)`: solo consultas SELECT (una sentencia SELECT/WITH, de solo lectura), máximo 50 filas.
    No lee `usuario` ni `sesion`. Los montos están en céntimos.
  - `validar(ruta, datos, token)`: crea registros (por ejemplo, un presupuesto con `ruta=presupuestos`) pasando por
    la API, nunca por SQLite. Requiere la API levantada (`poetry run uvicorn app.main:app --reload`).
    Rutas: `categorias`, `movimientos`, `presupuestos`, `usuarios`, `sesiones`.
  - Prompt `analizar_presupuestos(enfoque)`.
  - Todo queda en `logs/auditoria.jsonl`, incluidas las llamadas bloqueadas, sin contraseñas ni tokens.
- **presupuesto-contexto** (`mcp_servers/rag_server.py`): `buscar_codigo(consulta, cantidad=4)` busca por significado
  (español o inglés) en el código y la documentación indexados; `cantidad` entre 1 y 8. Devuelve ruta, líneas,
  nombre, distancia (menor = más parecido) y fragmento.
  **Úsalo ANTES de modificar algo que no sabes dónde está**, y luego lee el archivo para confirmar.
- Reindexar tras cambios en el código o la documentación (el índice no se actualiza solo; también si
  `buscar_codigo` dice que no hay índice): `poetry run python rag/indexar.py`.
- Probar presupuesto-archivos sin agente: `poetry run python scripts/probar_mcp.py mcp_servers/fs_server.py leer_archivo ruta=AGENTS.md`
  (por stdio) o, con el servidor levantado con `--http`, `poetry run python scripts/probar_mcp.py http://127.0.0.1:8765/mcp leer_archivo ruta=AGENTS.md`.
- Regenerar la configuración MCP de los agentes (`.mcp.json`, `.agents/mcp_config.json`, `.gemini/settings.json`,
  `.codex/config.toml`; no se versionan): `poetry run python scripts/configurar_mcp.py`.
