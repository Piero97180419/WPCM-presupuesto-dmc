# ADR 0005 — Servidor MCP de consultas de solo lectura sobre SQLite

- **Estado:** Aceptado
- **Fecha:** 2026-12-08

## Contexto
- AGENTS.md prohibía que un agente accediera directo a SQLite. Los datos de un usuario solo se leían por la API,
  con el token de ese usuario.
- Para analizar los presupuestos (por ejemplo, los que tienen mayor diferencia entre límite y gasto), un agente
  necesita hacer consultas agregadas. La API no tiene endpoints para eso.
- La base guarda hashes de contraseñas (`usuario.hash_contrasena`) y de tokens (`sesion.token_hash`).
- `scripts/configurar_mcp.py` registra todos los servidores de `mcp_servers/` en Claude Code, Antigravity,
  Gemini CLI y Codex. Un servidor nuevo queda disponible para los cuatro agentes.

## Decisión
- Se agrega `mcp_servers/db_server.py` ("presupuesto-db"). Es la **única** excepción a la regla de no acceder
  a SQLite, y solo para leer.
- `consulta_sql(sql)` tiene cinco capas de seguridad. Cualquiera de ellas basta para impedir una escritura:
  1. **Conexión de solo lectura:** URI `file:<ruta>?mode=ro`. Tampoco crea la base si no existe.
  2. **Authorizer:** solo permite `SQLITE_SELECT`, `SQLITE_READ` y `SQLITE_FUNCTION`. Además niega leer las
     tablas `usuario` y `sesion`. Quedan fuera las escrituras, `PRAGMA`, `ATTACH` y las CTE recursivas.
  3. **Una sola sentencia** (sin `;` intermedios), que debe empezar con `SELECT` o `WITH`.
  4. **Máximo 50 filas** por consulta (`fetchmany`), con un indicador `truncado`.
  5. **Auditoría:** cada llamada, también las bloqueadas, agrega una línea JSON a `logs/auditoria.jsonl`
     (`fecha`, `herramienta`, `entrada`, `resultado`). Del resultado de una consulta solo se guardan las
     columnas y la cantidad de filas, no los datos. Las contraseñas y los tokens se guardan como `***`.
- `validar(ruta, datos, token)` **nunca escribe en SQLite**. Hace POST a la API (`$PRESUPUESTO_API`, por defecto
  http://127.0.0.1:8000) en una de las rutas `categorias`, `movimientos`, `presupuestos`, `usuarios` o
  `sesiones`, con el token del usuario. Así siguen valiendo las reglas de la API: dueño, límites y ADR-0004.
- El servidor solo usa transporte stdio: no abre ningún puerto.

## Consecuencias
**(+)**
- Los agentes pueden analizar datos con SQL sin poder modificar la base.
- Los hashes de contraseñas y de tokens quedan fuera de su alcance.
- Toda consulta queda registrada, también los intentos bloqueados.
- Las altas siguen pasando por las validaciones de la API.

**(−)**
- `consulta_sql` **no filtra por `usuario_id`**: el agente ve las categorías, presupuestos y movimientos de todos
  los usuarios. Es aceptable porque la base es local, de una sola persona. Si la base pasa a ser compartida, hay
  que quitar este servidor o filtrar por el usuario del token.
- Un `;` dentro de un texto (`WHERE descripcion = 'a;b'`) también se rechaza como segunda sentencia.
- Las CTE recursivas no se permiten (el authorizer solo deja pasar tres acciones).
- `logs/auditoria.jsonl` crece sin límite. Está en `.gitignore`, y el servidor `presupuesto-archivos` no lo lee.
