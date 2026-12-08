"""Servidor MCP "presupuesto-db": consultas de solo lectura sobre la base y altas vía la API.

Excepción documentada a la regla "ningún agente accede directo a SQLite" (ADR-0005). Cinco capas de seguridad
en `consulta_sql`:
    1. Conexión de solo lectura: URI `file:<ruta>?mode=ro`. La base no se puede modificar ni crear.
    2. `set_authorizer`: solo SQLITE_SELECT, SQLITE_READ y SQLITE_FUNCTION. Además niega leer las tablas
       `usuario` y `sesion` (hashes de contraseñas y de tokens).
    3. Una sola sentencia, y debe empezar con SELECT o WITH.
    4. Máximo 50 filas por consulta (`fetchmany`).
    5. Auditoría: cada llamada (también las bloqueadas) agrega una línea JSON a `logs/auditoria.jsonl`.

`validar` nunca escribe en SQLite: hace POST a la API con el token del usuario, que aplica sus propias reglas.

SDK de MCP serie 2.x (`MCPServer`); no usar `mcp.server.fastmcp` ni `FastMCP`, que son de la 1.x.

Uso (solo stdio; lo lanza el cliente MCP):
    poetry run python mcp_servers/db_server.py

Con stdio, stdout es el canal del protocolo: nada se escribe con print(); el registro va a stderr.
"""

import json
import logging
import os
import re
import sqlite3
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

RAIZ = Path(__file__).resolve().parents[1]
RUTA_DB = Path(os.environ.get("PRESUPUESTO_DB") or RAIZ / "data" / "presupuesto.db")
API_URL = (os.environ.get("PRESUPUESTO_API") or "http://127.0.0.1:8000").rstrip("/")
ESQUEMA = RAIZ / "db" / "schema.sql"
AUDITORIA = Path(os.environ.get("PRESUPUESTO_AUDITORIA") or RAIZ / "logs" / "auditoria.jsonl")

MAX_FILAS = 50
TIMEOUT_API = 10.0  # segundos
# Rutas POST de la API (app/). Lista cerrada: el agente no elige URLs arbitrarias.
RUTAS_API = {"categorias", "movimientos", "presupuestos", "usuarios", "sesiones"}
# Tablas que la consulta no puede leer: hash_contrasena y token_hash. Se comparan sin distinguir mayúsculas.
TABLAS_PROHIBIDAS = {"usuario", "sesion"}
# Claves cuyo valor nunca va a la auditoría (contraseñas y tokens, también dentro de respuestas de la API).
CLAVES_SECRETAS = {"contrasena", "token", "authorization"}
OCULTO = "***"

ACCIONES_PERMITIDAS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
_EMPIEZA_CON_SELECT = re.compile(r"(SELECT|WITH)\b", re.IGNORECASE)

# En Windows stderr sale en cp1252 si está redirigido: "raíz" llegaría como "ra�z" al cliente MCP.
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
logging.basicConfig(
    stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s presupuesto-db: %(message)s"
)
log = logging.getLogger("presupuesto-db")
_candado_auditoria = threading.Lock()

servidor = MCPServer(
    name="presupuesto-db",
    instructions=(
        "Consultas de solo lectura (SELECT, máx. 50 filas) sobre la base de Presupuesto-DMC y altas vía la API. "
        "Lee primero el recurso esquema://presupuesto. Los montos y límites están en céntimos. "
        "Las tablas usuario y sesion no se pueden leer. Para crear datos usa validar, que pasa por la API."
    ),
)


# --- Capa 5: auditoría ----------------------------------------------------------------------


def _sin_secretos(valor: Any) -> Any:
    """Copia de `valor` con las contraseñas y tokens reemplazados por "***", a cualquier profundidad."""
    if isinstance(valor, dict):
        return {
            clave: OCULTO if str(clave).casefold() in CLAVES_SECRETAS else _sin_secretos(dato)
            for clave, dato in valor.items()
        }
    if isinstance(valor, list):
        return [_sin_secretos(dato) for dato in valor]
    return valor


def _auditar(herramienta: str, entrada: dict[str, Any], resultado: dict[str, Any]) -> None:
    """Agrega una línea JSON a logs/auditoria.jsonl. Nunca guarda contraseñas ni tokens."""
    linea = {
        "fecha": datetime.now(UTC).isoformat(timespec="seconds"),
        "herramienta": herramienta,
        "entrada": _sin_secretos(entrada),
        "resultado": _sin_secretos(resultado),
    }
    with _candado_auditoria:
        AUDITORIA.parent.mkdir(parents=True, exist_ok=True)
        with AUDITORIA.open("a", encoding="utf-8") as archivo:
            archivo.write(json.dumps(linea, ensure_ascii=False, default=str) + "\n")


# --- Capas 1 a 4: consulta de solo lectura ------------------------------------------------------


def _autorizar(accion: int, arg1: str | None, arg2: str | None, _bd: str | None, _origen: str | None) -> int:
    """Capa 2: solo lectura con SELECT; nunca las tablas usuario ni sesion."""
    if accion not in ACCIONES_PERMITIDAS:
        return sqlite3.SQLITE_DENY
    if accion == sqlite3.SQLITE_READ and (arg1 or "").casefold() in TABLAS_PROHIBIDAS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _conectar() -> sqlite3.Connection:
    """Capa 1: conexión de solo lectura. Con mode=ro SQLite tampoco crea la base si no existe."""
    uri = f"file:{quote(RUTA_DB.resolve().as_posix(), safe='/:')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.set_authorizer(_autorizar)
    return conn


def _validar_sql(sql: str) -> str:
    """Capa 3: una sola sentencia, que empiece con SELECT o WITH. Devuelve la sentencia sin el ";" final."""
    sentencia = sql.strip().rstrip(";").strip()
    if ";" in sentencia:
        raise ToolError("Solo se permite una sentencia por consulta")
    if not _EMPIEZA_CON_SELECT.match(sentencia):
        raise ToolError("Solo se permiten consultas SELECT")
    return sentencia


def _valor_json(valor: Any) -> Any:
    return valor.hex() if isinstance(valor, bytes) else valor


def _consultar(sql: str) -> dict[str, Any]:
    sentencia = _validar_sql(sql)
    try:
        conn = _conectar()
        try:
            cursor = conn.execute(sentencia)
            filas = cursor.fetchmany(MAX_FILAS + 1)  # capa 4: una de más solo para saber si hubo recorte
            columnas = [descripcion[0] for descripcion in cursor.description or ()]
        finally:
            conn.close()
    except sqlite3.Error as error:
        raise ToolError(f"La base rechazó la consulta: {error}") from None
    return {
        "columnas": columnas,
        "filas": [[_valor_json(valor) for valor in fila] for fila in filas[:MAX_FILAS]],
        "truncado": len(filas) > MAX_FILAS,
    }


@servidor.tool()
def consulta_sql(sql: str) -> dict[str, Any]:
    """Ejecuta UNA consulta SELECT de solo lectura sobre la base de Presupuesto-DMC.

    Args:
        sql: una sola sentencia que empiece con SELECT o WITH (por ejemplo
            "SELECT mes, limite FROM presupuesto WHERE usuario_id = 1"). Sin ";" intermedios:
            un ";" dentro de un texto también cuenta como segunda sentencia.

    Lee antes el recurso esquema://presupuesto. Montos y límites están en céntimos (INTEGER).
    Tablas legibles: categoria, presupuesto, movimiento. Las tablas usuario y sesion están bloqueadas.
    Devuelve {"columnas": [...], "filas": [[...], ...], "truncado": bool}: como máximo 50 filas;
    "truncado" es true si había más (agrega WHERE, GROUP BY o LIMIT para afinar).
    Error si hay más de una sentencia, si no es SELECT/WITH o si la base la rechaza
    (escrituras, PRAGMA, ATTACH, CTE recursivas o tablas bloqueadas: "not authorized").
    """
    entrada = {"sql": sql}
    try:
        resultado = _consultar(sql)
    except ToolError as error:
        log.warning("consulta_sql bloqueada: %s", error)
        _auditar("consulta_sql", entrada, {"ok": False, "error": str(error)})
        raise
    # A la auditoría va el tamaño del resultado, no los datos: el log no debe copiar datos personales.
    _auditar(
        "consulta_sql",
        entrada,
        {"ok": True, "columnas": resultado["columnas"], "filas": len(resultado["filas"]),
         "truncado": resultado["truncado"]},
    )
    log.info("consulta_sql: %d filas", len(resultado["filas"]))
    return resultado


# --- Altas: siempre vía la API ------------------------------------------------------------------


def _cliente_http() -> httpx.Client:
    """Cliente HTTP de la API. Las pruebas lo reemplazan por el TestClient de FastAPI."""
    return httpx.Client(base_url=API_URL, timeout=TIMEOUT_API)


def _detalle(respuesta: httpx.Response) -> str:
    try:
        cuerpo = respuesta.json()
    except ValueError:
        return respuesta.text or respuesta.reason_phrase
    detalle = cuerpo.get("detail", cuerpo) if isinstance(cuerpo, dict) else cuerpo
    return detalle if isinstance(detalle, str) else json.dumps(_sin_secretos(detalle), ensure_ascii=False)


def _enviar(ruta: str, datos: dict[str, Any], token: str | None) -> dict[str, Any]:
    ruta = ruta.strip().strip("/")
    if ruta not in RUTAS_API:
        raise ToolError(f"Ruta no permitida: '{ruta}'. Usa una de: {', '.join(sorted(RUTAS_API))}")
    cabeceras = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        with _cliente_http() as cliente:
            respuesta = cliente.post(f"/{ruta}", json=datos, headers=cabeceras)
    except httpx.HTTPError as error:
        raise ToolError(f"No se pudo conectar con la API en {API_URL}: {error}") from None
    if respuesta.status_code != 201:
        raise ToolError(f"La API rechazó el pedido ({respuesta.status_code}): {_detalle(respuesta)}")
    return respuesta.json()


@servidor.tool()
def validar(ruta: str, datos: dict[str, Any], token: str | None = None) -> dict[str, Any]:
    """Crea un registro haciendo POST a la API de Presupuesto-DMC, que valida y guarda. Nunca escribe en SQLite.

    Args:
        ruta: una de "categorias", "movimientos", "presupuestos", "usuarios" o "sesiones".
        datos: el cuerpo JSON que espera la API, por ejemplo
            {"nombre": "Comida", "tipo": "gasto"} para categorias, o
            {"categoria_id": 1, "mes": "2026-12", "limite": "500.00"} para presupuestos
            (montos como texto en unidades, no en céntimos). Ver /docs de la API.
        token: token de sesión del usuario (Authorization: Bearer). Obligatorio salvo en usuarios y sesiones.

    Devuelve el registro creado, tal como lo responde la API (201).
    Error "La API rechazó el pedido (<código>): <detalle>" si la API responde otro código
    (401 sin token válido, 409 conflicto o límite superado, 422 datos inválidos).
    """
    entrada = {"ruta": ruta, "datos": datos, "token": OCULTO if token else None}
    try:
        creado = _enviar(ruta, datos, token)
    except ToolError as error:
        log.warning("validar %r rechazado: %s", ruta, error)
        _auditar("validar", entrada, {"ok": False, "error": str(error)})
        raise
    _auditar("validar", entrada, {"ok": True, "creado": creado})
    log.info("validar %r: creado", ruta)
    return creado


# --- Recurso y prompt -------------------------------------------------------------------------


@servidor.resource(
    "esquema://presupuesto",
    name="esquema",
    description="Esquema SQL de la base de Presupuesto-DMC (db/schema.sql): tablas, columnas y reglas.",
    mime_type="text/plain",
)
def esquema() -> str:
    return ESQUEMA.read_text(encoding="utf-8")


@servidor.prompt(description="Analiza los presupuestos con consultas SELECT y responde con tabla y conclusiones.")
def analizar_presupuestos(enfoque: str = "presupuestos con mayor diferencia") -> str:
    return (
        f"Analiza la base de Presupuesto-DMC con este enfoque: {enfoque}.\n\n"
        "Sigue estos 3 pasos:\n"
        "1. Lee el recurso esquema://presupuesto para conocer las tablas y columnas. Los montos y límites "
        "están en céntimos; las tablas usuario y sesion no se pueden leer.\n"
        "2. Consulta los datos con la herramienta consulta_sql, solo con SELECT (una sentencia, máx. 50 filas). "
        "Compara presupuesto.limite con la suma de movimiento.monto de los gastos con estado 'registrado' "
        "de la misma categoría y mes (substr(fecha, 1, 7) = mes).\n"
        "3. Responde con una tabla en Markdown (montos convertidos a unidades, con 2 decimales) y "
        "exactamente 3 conclusiones breves."
    )


if __name__ == "__main__":
    log.info("base %s · API %s · stdio", RUTA_DB, API_URL)
    servidor.run("stdio")
