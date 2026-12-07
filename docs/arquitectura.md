# Arquitectura de Presupuesto-DMC

Stack y justificación: ver [ADR 0001](adr/0001-stack.md). Estructura modular: ver [ADR 0002](adr/0002-structure.md).

## 1. Contexto (C4 nivel 1)

```mermaid
flowchart LR
    cliente["👤 Usuarios de presupuesto<br/>inician sesión y registran ingresos y gastos"]
    dev["👤 Desarrollador"]
    agente["🤖 Agente IA<br/>lee, prueba y modifica"]
    sistema["Presupuesto-DMC<br/>[Sistema multiusuario]<br/>saldo del mes por categoría"]

    cliente -->|"usa con usuario y contraseña"| sistema
    dev -->|"desarrolla y opera"| sistema
    dev -->|"delega tareas"| agente
    agente -->|"consulta y cambia"| sistema
```

## 2. Contenedores (C4 nivel 2)

```mermaid
flowchart LR
    cliente["👤 Usuarios de presupuesto"]
    agente["🤖 Agente IA"]

    subgraph sistema["Presupuesto-DMC"]
        ui["Pantalla<br/>[Streamlit]"]
        subgraph api["API [FastAPI]"]
            usuarios["Contexto<br/>Usuarios"]
            categorias["Contexto<br/>Categorías"]
            presupuestos["Contexto<br/>Presupuestos"]
            movimientos["Contexto<br/>Movimientos"]
            resumen["Resumen<br/>[solo lectura]"]
        end
        mcp["Servidores MCP"]
        db[("SQLite WAL<br/>data/presupuesto.db")]
    end

    cliente -->|"usa"| ui
    ui -->|"HTTP/JSON + Bearer token"| api
    api -->|"SQL param. vía db.py"| db
    agente -->|"MCP"| mcp
    mcp -->|"lecturas y escrituras vía HTTP<br/>con el token de un usuario"| api
```

**Reglas clave**
- **Solo la API toca SQLite.** Ni la pantalla ni los agentes (MCP) acceden directo a la base: todo pasa por la API, que autentica, filtra por usuario, valida con Pydantic y está cubierta por pruebas.
- Un agente actúa siempre **en nombre de un usuario**, con su token. Por eso ve exactamente lo mismo que ese usuario (sus movimientos y finanzas) y nunca los datos de otros, ni los hashes de contraseñas y tokens.

## 3. Componentes de la API (C4 nivel 3)

Monolito modular (ADR 0002): un router por contexto, cada uno dueño de sus tablas, más los módulos compartidos.

| Componente | Tipo | Responsabilidad |
|---|---|---|
| `app/main.py` | Arranque | Crea la app FastAPI. Al arrancar aplica las migraciones (`inicializar()`) y borra las sesiones vencidas. Incluye un router por contexto, expone `GET /salud` (público) y responde los 422 sin el campo `input`, para no devolver nunca lo recibido (por ejemplo, una contraseña). |
| `app/usuarios.py` | Router | Contexto **usuarios** (dueño de `usuario` y `sesion`): registro (`POST /usuarios`, 409 si el nombre ya existe), inicio de sesión (`POST /sesiones`, que devuelve un token válido por 24 h; 401 con el mismo mensaje si el usuario no existe o la contraseña no coincide) y cierre (`DELETE /sesiones/actual`, 204). Las dos rutas con credenciales aceptan como máximo 30 peticiones por minuto por IP y por nombre de usuario; si se supera, 409 con `Retry-After` (`app/limites.py`, ADR-0004). Expone la dependencia `usuario_actual`, que responde 401 si el token falta, no existe o venció; una sesión vencida se borra al intentar usarla y cuando su dueño vuelve a iniciar sesión. |
| `app/categorias.py` | Router | Contexto **categorías** (dueño de `categoria`): `GET /categorias` (`?tipo=` opcional) y `POST /categorias` (409 si se repiten nombre y tipo). Funciones públicas `obtener_categoria(conn, usuario_id, id)` y `listar_categorias(conn, usuario_id, tipo=None)`. |
| `app/presupuestos.py` | Router | Contexto **presupuestos** (dueño de `presupuesto`): `GET /presupuestos` (`?mes=` opcional) y `POST /presupuestos`, solo para categorías de gasto (404 si la categoría no existe o es de otro usuario, 422 si no es de gasto, 409 si ya existe uno para esa categoría y mes). Función pública `limite_de(conn, usuario_id, categoria_id, mes)`. |
| `app/movimientos.py` | Router | Contexto **movimientos** (dueño de `movimiento`): `GET /movimientos` (`?mes=` opcional) y `POST /movimientos`. 404 si la categoría no existe o es de otro usuario, 422 si está inactiva o su tipo no coincide, 409 si un gasto supera el presupuesto del mes. Funciones públicas `totales_del_mes(conn, usuario_id, mes)` y `gasto_por_categoria(conn, usuario_id, mes)`. |
| `app/resumen.py` | Router (solo lectura) | No tiene tablas. `GET /resumen?mes=YYYY-MM`: saldo del mes y gasto por categoría del usuario actual, calculados con las funciones públicas de `movimientos`, `categorias` y `presupuestos` dentro de una sola transacción de lectura (`db.lectura`), para que totales y detalle salgan del mismo momento. |
| `app/limites.py` | Límite de peticiones | Ventana deslizante en memoria (30 por minuto por clave). La usa `usuarios.py` con las claves `ip:<ip>` y `usuario:<nombre>`. Es por proceso (ADR-0004). |
| `app/modelos.py` | Modelos Pydantic | Contratos. Entrada (rechazan campos desconocidos, incluido `usuario_id`): `UsuarioNuevo`, `Credenciales`, `CategoriaNueva`, `PresupuestoNuevo`, `MovimientoNuevo` (monto > 0 con hasta 2 decimales, tipo ingreso/gasto). Salida: `Usuario`, `Sesion` (token), `Categoria`, `Presupuesto`, `Movimiento`, `Resumen` con `GastoCategoria`, y `Error`. Los montos salen como texto con 2 decimales; `a_centimos` y `desde_centimos` los convierten. Ninguna respuesta incluye hashes ni `usuario_id`. |
| `app/db.py` | Acceso a datos | Conexión SQLite con `PRAGMA foreign_keys = ON` y `journal_mode = WAL`. Al arrancar aplica las migraciones pendientes con `app/migraciones.py` (ADR-0003) y da una transacción `BEGIN IMMEDIATE` para escrituras que validan y luego insertan. Ruta por defecto `data/presupuesto.db` (crea `data/` si no existe); la variable de entorno `PRESUPUESTO_DB` la cambia, y las pruebas de la API la apuntan a un archivo temporal (`:memory:` solo sirve con una única conexión de `conectar()`, porque cada conexión en memoria es una base distinta). Interfaz: `conectar()` (autocommit, filas `sqlite3.Row`), `transaccion(conn)` (`BEGIN IMMEDIATE`), `lectura(conn)` (varias lecturas sobre un mismo momento), `inicializar()` (la llama `main.py` al arrancar) y `get_conn()` (dependencia de FastAPI: una conexión por petición). |

```mermaid
flowchart LR
    ui["Pantalla<br/>[Streamlit]"]
    sqlite[("SQLite<br/>data/presupuesto.db")]

    subgraph api["API [FastAPI]"]
        main["main.py<br/>[arranque]"]

        subgraph routers["Routers"]
            usu["usuarios.py<br/>[autenticación]"]
            cat["categorias.py"]
            pre["presupuestos.py"]
            mov["movimientos.py"]
            res["resumen.py<br/>[solo lectura]"]
        end

        modelos["modelos.py<br/>[Pydantic]"]
        db["db.py<br/>[acceso a datos]"]
    end

    ui -->|"HTTP/JSON + Bearer"| main
    main -->|"include_router"| usu
    main -->|"include_router"| cat
    main -->|"include_router"| pre
    main -->|"include_router"| mov
    main -->|"include_router"| res

    cat -.->|"usuario_actual"| usu
    pre -.->|"usuario_actual"| usu
    mov -.->|"usuario_actual"| usu
    res -.->|"usuario_actual"| usu

    usu -->|"valida con"| modelos
    cat -->|"valida con"| modelos
    pre -->|"valida con"| modelos
    mov -->|"valida con"| modelos
    res -->|"responde con"| modelos

    mov -.->|"consulta límite"| pre
    mov -.->|"consulta categoría"| cat
    pre -.->|"consulta categoría"| cat
    res -.->|"pide totales"| mov

    usu -->|"get_conn"| db
    cat -->|"get_conn"| db
    pre -->|"get_conn"| db
    mov -->|"get_conn"| db

    db -->|"SQL param."| sqlite
```

**Cómo se conectan**
1. La pantalla (`ui/streamlit_app.py`) inicia sesión con `POST /sesiones`, guarda el token solo en `st.session_state` y lo envía en `Authorization: Bearer` en cada petición. Todas sus llamadas pasan por `ui/cliente_api.py` (httpx, URL en `$PRESUPUESTO_API_URL`); nunca importa `sqlite3` ni `app/`. Si la API responde 401, vuelve a la pantalla de acceso. El aspecto (paleta clara y oscura, tipografía, bordes) se define en `.streamlit/config.toml`, no en el código.
2. `main.py` enruta la petición al router de su contexto. El router obtiene el usuario con `usuario_actual` y valida la entrada con un modelo de `modelos.py`.
3. El router usa la conexión de `db.py` para ejecutar SQL parametrizado, siempre filtrado por `usuario_id`.
4. La respuesta sale serializada con un modelo Pydantic.

**Reglas**
- Cada contexto es dueño de sus tablas (ADR 0002). Los demás contextos las leen solo con sus funciones públicas, nunca con SQL directo.
- Todo endpoint, salvo `/salud`, `POST /usuarios` y `POST /sesiones`, exige `usuario_actual`. Un recurso de otro usuario responde 404, no 403, para no revelar que existe.
- `movimientos.py` solo **consulta** el límite de `presupuestos` y la categoría de `categorias`; no modifica sus datos ni su lógica.
- Para validar el presupuesto, `movimientos.py` lee el límite, suma el gasto registrado del mes e inserta, todo dentro de la misma transacción `BEGIN IMMEDIATE`. Así dos gastos simultáneos no pueden pasar juntos el límite.
- `resumen.py` no guarda el saldo en ninguna tabla: lo calcula (ingresos − gastos del mes) para tener una sola fuente de verdad.
- Ningún router abre conexiones por su cuenta: todo acceso a SQLite pasa por `db.py`.
- Las funciones públicas reciben la conexión (`conn`) como primer parámetro, para que quien las llama las use dentro de su propia transacción.
- Las contraseñas y los tokens nunca se guardan en texto plano ni aparecen en los logs ni en las respuestas de error.
- Un 409 puede significar un conflicto con los datos (duplicado, presupuesto superado) o demasiadas peticiones en las rutas con credenciales; el `detail` lo distingue y el segundo trae `Retry-After` (ADR-0004).
- Las sesiones cerradas y las vencidas se borran (ver `usuarios.py` y `main.py`).

## 4. Modelo de datos (SQLite)

Convenciones:
- Archivo `data/presupuesto.db`. En modo WAL, SQLite crea a su lado `-wal` y `-shm`, que también guardan datos de usuarios; los tres están en `.gitignore`.
- Tablas `STRICT`.
- Montos en `INTEGER` de céntimos; la API recibe decimales y los routers los convierten.
- Fechas en `TEXT` ISO.
- El esquema se construye con las migraciones numeradas de `db/migraciones/`, y la base guarda su versión en `PRAGMA user_version` (ADR-0003). `db/schema.sql` es la foto de referencia del esquema final.
- Cada tabla de datos lleva `usuario_id`. Las claves foráneas compuestas con `usuario_id` impiden mezclar datos de dos usuarios aunque el código se equivoque.

| Tabla (dueño) | Columnas | Restricciones |
|---|---|---|
| `usuario` (`usuarios.py`) | `id` PK, `nombre_usuario`, `hash_contrasena`, `creado_en` | `nombre_usuario` UNIQUE `COLLATE NOCASE` (no se permiten `Ana` y `ana` a la vez) y no vacío; `hash_contrasena` NOT NULL (Argon2id). |
| `sesion` (`usuarios.py`) | `id` PK, `usuario_id`, `token_hash`, `creada_en`, `expira_en` | FK `usuario_id` → `usuario` ON DELETE CASCADE; `token_hash` UNIQUE (SHA-256 del token); `expira_en > creada_en`. |
| `categoria` (`categorias.py`) | `id` PK, `usuario_id`, `nombre`, `tipo`, `estado` | FK `usuario_id` → `usuario`; `tipo` IN (`ingreso`,`gasto`); `estado` IN (`activa`,`inactiva`) DEFAULT `activa`; `nombre` no vacío; UNIQUE (`usuario_id`, `nombre`, `tipo`); UNIQUE (`id`, `usuario_id`, `tipo`) como destino de las FK compuestas. |
| `presupuesto` (`presupuestos.py`) | `id` PK, `usuario_id`, `categoria_id`, `tipo_categoria`, `mes`, `limite`, `estado` | `tipo_categoria` = `gasto` (fijo); FK (`categoria_id`, `usuario_id`, `tipo_categoria`) → `categoria` (`id`, `usuario_id`, `tipo`), así que solo acepta categorías de gasto del mismo usuario; `mes` con formato `YYYY-MM` válido (`date(mes || '-01') IS mes || '-01'`); `limite` > 0; `estado` IN (`abierto`,`cerrado`); UNIQUE (`usuario_id`, `categoria_id`, `mes`). |
| `movimiento` (`movimientos.py`) | `id` PK, `usuario_id`, `categoria_id`, `tipo`, `monto`, `fecha`, `descripcion`, `estado`, `creado_en` | FK (`categoria_id`, `usuario_id`, `tipo`) → `categoria` (`id`, `usuario_id`, `tipo`), así que el tipo coincide con el de la categoría y ambos son del mismo usuario; `monto` > 0; `fecha IS date(fecha)` (con `IS`, porque un `CHECK` que da `NULL` se aprueba); `estado` IN (`registrado`,`anulado`) DEFAULT `registrado`; `descripcion` opcional. |

Índices:
- `movimiento (usuario_id, fecha)` para el saldo del mes.
- `movimiento (categoria_id, fecha)` para el gasto por categoría, la validación de presupuesto y la FK.
- `sesion (usuario_id)` para la FK y para cerrar todas las sesiones de un usuario.
- Los UNIQUE ya indexan `usuario`, `sesion.token_hash`, `categoria` y `presupuesto`.

Lo que el esquema no impone, y lo validan los routers:
- Gasto que supera el límite: 409.
- Categoría inactiva: 422.
- Presupuesto cerrado: no se edita.
- Sesión vencida: 401.

Además, el saldo y el consumo cuentan solo movimientos `registrado`. Un gasto sin presupuesto definido se acepta, y uno que deja el consumo justo en el límite también.
