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
