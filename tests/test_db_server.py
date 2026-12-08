"""Pruebas del servidor MCP "presupuesto-db" (mcp_servers/db_server.py).

- Las 5 capas de consulta_sql: solo lectura, authorizer, una sentencia SELECT, 50 filas y auditoría.
- validar: crea por la API real (TestClient sobre una base temporal), nunca escribe en SQLite.
- Recurso esquema://presupuesto, prompt analizar_presupuestos y arranque por stdio.
Todo usa bases en tmp_path: nunca toca data/ ni logs/ del proyecto.
"""

import ast
import json
import sqlite3
import sys
from contextlib import nullcontext
from pathlib import Path

import httpx
import pytest
from mcp import Client, StdioServerParameters
from mcp.server.mcpserver.exceptions import ToolError

from mcp_servers import db_server
from tests.conftest import CONTRASENA, crear_categoria

SERVIDOR = Path(db_server.__file__)
REPO = SERVIDOR.parents[1]


@pytest.fixture
def auditoria(tmp_path, monkeypatch):
    ruta = tmp_path / "logs" / "auditoria.jsonl"
    monkeypatch.setattr(db_server, "AUDITORIA", ruta)
    return ruta


@pytest.fixture
def base(cliente, ruta_db, ana, beto, auditoria, monkeypatch):
    """Base migrada por la API, con una categoría de cada usuario. validar habla con ese mismo TestClient."""
    crear_categoria(cliente, ana, "Comida")
    crear_categoria(cliente, beto, "Taxi")
    monkeypatch.setattr(db_server, "RUTA_DB", ruta_db)
    monkeypatch.setattr(db_server, "_cliente_http", lambda: nullcontext(cliente))
    return ruta_db


async def _llamar(herramienta: str, **argumentos):
    async with Client(db_server.servidor) as cliente:
        return await cliente.call_tool(herramienta, argumentos)


def _texto(resultado) -> str:
    return "".join(bloque.text for bloque in resultado.content)


def _lineas(ruta: Path) -> list[dict]:
    return [json.loads(linea) for linea in ruta.read_text(encoding="utf-8").splitlines()]


# --- Descubrimiento ------------------------------------------------------------------------------


@pytest.mark.anyio
async def test_expone_herramientas_recurso_y_prompt():
    async with Client(db_server.servidor) as cliente:
        assert cliente.server_info.name == "presupuesto-db"
        herramientas = {h.name: h for h in (await cliente.list_tools()).tools}
        recursos = [str(r.uri) for r in (await cliente.list_resources()).resources]
        prompts = {p.name: p for p in (await cliente.list_prompts()).prompts}
    assert set(herramientas) == {"consulta_sql", "validar"}
    assert herramientas["consulta_sql"].input_schema["required"] == ["sql"]
    assert set(herramientas["validar"].input_schema["required"]) == {"ruta", "datos"}
    assert recursos == ["esquema://presupuesto"]
    assert set(prompts) == {"analizar_presupuestos"}


# --- consulta_sql: resultado normal ----------------------------------------------------------------


@pytest.mark.anyio
async def test_consulta_devuelve_columnas_y_filas(base):
    resultado = await _llamar("consulta_sql", sql="select nombre, tipo from categoria order by nombre;")
    assert not resultado.is_error, _texto(resultado)
    assert resultado.structured_content == {
        "columnas": ["nombre", "tipo"], "filas": [["Comida", "gasto"], ["Taxi", "gasto"]], "truncado": False,
    }


@pytest.mark.anyio
async def test_acepta_with_no_recursivo(base):
    resultado = await _llamar("consulta_sql", sql="WITH c AS (SELECT nombre FROM categoria) SELECT count(*) FROM c")
    assert resultado.structured_content["filas"] == [[2]]


# --- Capa 1: conexión de solo lectura --------------------------------------------------------------


def test_la_conexion_es_de_solo_lectura_aun_sin_authorizer(base):
    conn = db_server._conectar()
    try:
        conn.set_authorizer(None)  # quita la capa 2: la capa 1 sola debe bastar
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("INSERT INTO categoria (usuario_id, nombre, tipo) VALUES (1, 'x', 'gasto')")
    finally:
        conn.close()


@pytest.mark.anyio
async def test_no_crea_la_base_si_no_existe(tmp_path, auditoria, monkeypatch):
    ruta = tmp_path / "carpeta con espacios" / "no_existe.db"
    monkeypatch.setattr(db_server, "RUTA_DB", ruta)
    resultado = await _llamar("consulta_sql", sql="SELECT 1")
    assert resultado.is_error
    assert "La base rechazó la consulta: unable to open database file" in _texto(resultado)
    assert not ruta.exists()


def test_abre_rutas_con_espacios_y_caracteres_de_uri(tmp_path, monkeypatch):
    ruta = tmp_path / "con espacios #1 %20" / "x.db"
    ruta.parent.mkdir()
    sqlite3.connect(ruta).close()
    monkeypatch.setattr(db_server, "RUTA_DB", ruta)
    conn = db_server._conectar()
    try:
        assert conn.execute("SELECT 1").fetchone() == (1,)
    finally:
        conn.close()


# --- Capa 2: authorizer -------------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("sql", "motivo"),
    [
        ("WITH x AS (SELECT 1) DELETE FROM categoria", "not authorized"),
        ("WITH x AS (SELECT 1) INSERT INTO categoria (usuario_id, nombre, tipo) VALUES (1, 'z', 'gasto')",
         "not authorized"),
        ("WITH x AS (SELECT 1) UPDATE categoria SET nombre = 'z'", "not authorized"),
        ("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT i FROM n", "not authorized"),
        ("SELECT * FROM usuario", "access to usuario.id is prohibited"),
        ("SELECT token_hash FROM SESION", "access to sesion.token_hash is prohibited"),
        ("SELECT c.nombre FROM categoria c JOIN usuario u ON u.id = c.usuario_id", "access to usuario.id is prohibited"),
    ],
)
async def test_el_authorizer_niega_escrituras_y_tablas_protegidas(base, sql, motivo):
    resultado = await _llamar("consulta_sql", sql=sql)
    assert resultado.is_error
    assert f"La base rechazó la consulta: {motivo}" in _texto(resultado)
    filas = sqlite3.connect(base).execute("SELECT nombre FROM categoria ORDER BY nombre").fetchall()
    assert filas == [("Comida",), ("Taxi",)]  # nada cambió


@pytest.mark.parametrize(
    ("accion", "tabla", "esperado"),
    [
        (sqlite3.SQLITE_SELECT, None, sqlite3.SQLITE_OK),
        (sqlite3.SQLITE_READ, "movimiento", sqlite3.SQLITE_OK),
        (sqlite3.SQLITE_FUNCTION, None, sqlite3.SQLITE_OK),
        (sqlite3.SQLITE_READ, "Usuario", sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_INSERT, "categoria", sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_PRAGMA, "user_version", sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_ATTACH, "otra.db", sqlite3.SQLITE_DENY),
    ],
)
def test_autorizar(accion, tabla, esperado):
    assert db_server._autorizar(accion, tabla, None, "main", None) == esperado


# --- Capa 3: una sola sentencia SELECT ------------------------------------------------------------


@pytest.mark.parametrize(
    ("sql", "mensaje"),
    [
        ("SELECT 1; DROP TABLE categoria", "Solo se permite una sentencia por consulta"),
        ("SELECT 1;;SELECT 2", "Solo se permite una sentencia por consulta"),
        ("DELETE FROM categoria", "Solo se permiten consultas SELECT"),
        ("PRAGMA user_version", "Solo se permiten consultas SELECT"),
        ("ATTACH 'x.db' AS x", "Solo se permiten consultas SELECT"),
        ("SELECTX 1", "Solo se permiten consultas SELECT"),
        ("", "Solo se permiten consultas SELECT"),
    ],
)
def test_validar_sql_rechaza(sql, mensaje):
    with pytest.raises(ToolError, match=f"^{mensaje}$"):
        db_server._validar_sql(sql)


@pytest.mark.parametrize("sql", ["SELECT 1", "  select 1 ;  ", "With x AS (SELECT 1) SELECT * FROM x;"])
def test_validar_sql_acepta(sql):
    assert db_server._validar_sql(sql).rstrip().endswith(("1", "x"))


# --- Capa 4: máximo 50 filas ----------------------------------------------------------------------


@pytest.mark.anyio
async def test_devuelve_como_maximo_50_filas(base, sql):
    for i in range(60):
        sql("INSERT INTO categoria (usuario_id, nombre, tipo) VALUES (1, ?, 'ingreso')", (f"c{i:02}",))
    resultado = await _llamar("consulta_sql", sql="SELECT nombre FROM categoria WHERE tipo = 'ingreso'")
    assert len(resultado.structured_content["filas"]) == db_server.MAX_FILAS == 50
    assert resultado.structured_content["truncado"] is True


# --- Capa 5: auditoría ------------------------------------------------------------------------------


@pytest.mark.anyio
async def test_audita_consultas_permitidas_y_bloqueadas(base, auditoria):
    await _llamar("consulta_sql", sql="SELECT nombre FROM categoria")
    await _llamar("consulta_sql", sql="DROP TABLE categoria")
    await _llamar("consulta_sql", sql="SELECT * FROM usuario")
    ok, bloqueo, negada = _lineas(auditoria)
    assert set(ok) == {"fecha", "herramienta", "entrada", "resultado"}
    assert ok["herramienta"] == "consulta_sql" and ok["entrada"] == {"sql": "SELECT nombre FROM categoria"}
    assert ok["resultado"] == {"ok": True, "columnas": ["nombre"], "filas": 2, "truncado": False}
    assert "Comida" not in auditoria.read_text(encoding="utf-8")  # el tamaño del resultado, no los datos
    assert bloqueo["resultado"] == {"ok": False, "error": "Solo se permiten consultas SELECT"}
    assert negada["resultado"] == {"ok": False, "error": "La base rechazó la consulta: access to usuario.id is prohibited"}


@pytest.mark.anyio
async def test_la_auditoria_nunca_guarda_contrasenas_ni_tokens(base, auditoria):
    credenciales = {"nombre_usuario": "carla", "contrasena": CONTRASENA}
    assert not (await _llamar("validar", ruta="usuarios", datos=credenciales)).is_error
    sesion = await _llamar("validar", ruta="sesiones", datos=credenciales)
    token = sesion.structured_content["token"]
    await _llamar("validar", ruta="categorias", datos={"nombre": "Luz", "tipo": "gasto"}, token=token)
    await _llamar("validar", ruta="categorias", datos={"nombre": "Luz", "tipo": "gasto"}, token=token)  # 409
    texto = auditoria.read_text(encoding="utf-8")
    assert CONTRASENA not in texto and token not in texto
    lineas = _lineas(auditoria)
    assert [linea["herramienta"] for linea in lineas] == ["validar"] * 4
    assert lineas[1]["resultado"]["creado"]["token"] == "***"
    assert lineas[2]["entrada"]["token"] == "***" and lineas[2]["resultado"]["ok"] is True
    assert lineas[3]["resultado"]["ok"] is False


# --- validar: altas por la API --------------------------------------------------------------------


@pytest.mark.anyio
async def test_validar_crea_por_la_api(base, ana):
    token = ana["Authorization"].removeprefix("Bearer ")
    resultado = await _llamar("validar", ruta="/categorias/", datos={"nombre": "Sueldo", "tipo": "ingreso"},
                              token=token)
    assert not resultado.is_error, _texto(resultado)
    assert resultado.structured_content["nombre"] == "Sueldo"
    consulta = await _llamar("consulta_sql", sql="SELECT usuario_id FROM categoria WHERE nombre = 'Sueldo'")
    assert consulta.structured_content["filas"] == [[1]]  # de ana, el dueño del token


@pytest.mark.anyio
async def test_validar_no_modifica_datos_de_otro_usuario(base, ana):
    token = ana["Authorization"].removeprefix("Bearer ")
    categoria_de_beto = 2
    resultado = await _llamar(
        "validar", ruta="presupuestos", datos={"categoria_id": categoria_de_beto, "mes": "2026-12", "limite": "10.00"},
        token=token,
    )
    assert resultado.is_error
    assert "La API rechazó el pedido (4" in _texto(resultado)
    assert sqlite3.connect(base).execute("SELECT count(*) FROM presupuesto").fetchone() == (0,)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("argumentos", "mensaje"),
    [
        ({"ruta": "categorias", "datos": {"nombre": "X", "tipo": "gasto"}}, "La API rechazó el pedido (401): "),
        ({"ruta": "categorias", "datos": {"nombre": "X", "tipo": "otro"}, "token": "x"}, "La API rechazó el pedido (4"),
        ({"ruta": "usuarios", "datos": {"nombre_usuario": "ana", "contrasena": CONTRASENA}},
         "La API rechazó el pedido (409): El nombre de usuario ya existe."),
        ({"ruta": "../admin", "datos": {}}, "Ruta no permitida: '../admin'"),
        ({"ruta": "http://otro.host/x", "datos": {}}, "Ruta no permitida"),
    ],
)
async def test_validar_da_error_claro(base, argumentos, mensaje):
    resultado = await _llamar("validar", **argumentos)
    assert resultado.is_error
    assert mensaje in _texto(resultado)


@pytest.mark.anyio
async def test_validar_sin_api_levantada(auditoria, monkeypatch):
    monkeypatch.setattr(db_server, "_cliente_http", lambda: httpx.Client(base_url="http://127.0.0.1:1", timeout=2))
    resultado = await _llamar("validar", ruta="sesiones", datos={"nombre_usuario": "a", "contrasena": CONTRASENA})
    assert resultado.is_error
    assert "No se pudo conectar con la API" in _texto(resultado)


def test_el_servidor_no_escribe_en_sqlite():
    """La única conexión es la de _conectar (mode=ro) y no hay SQL de escritura en el código."""
    codigo = SERVIDOR.read_text(encoding="utf-8")
    assert codigo.count("sqlite3.connect(") == 1 and "?mode=ro" in codigo
    for palabra in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "CREATE "):
        assert palabra not in codigo


# --- Recurso y prompt ---------------------------------------------------------------------------------


@pytest.mark.anyio
async def test_recurso_esquema_es_schema_sql():
    async with Client(db_server.servidor) as cliente:
        resultado = await cliente.read_resource("esquema://presupuesto")
    assert resultado.contents[0].text == (REPO / "db" / "schema.sql").read_text(encoding="utf-8")


@pytest.mark.anyio
async def test_prompt_tiene_los_3_pasos():
    async with Client(db_server.servidor) as cliente:
        por_defecto = await cliente.get_prompt("analizar_presupuestos")
        otro = await cliente.get_prompt("analizar_presupuestos", {"enfoque": "gasto de diciembre"})
    texto = por_defecto.messages[0].content.text
    assert "presupuestos con mayor diferencia" in texto
    for paso in ("1. Lee el recurso esquema://presupuesto", "2. Consulta", "SELECT", "3. Responde con una tabla",
                 "3 conclusiones"):
        assert paso in texto
    assert "gasto de diciembre" in otro.messages[0].content.text


# --- stdout es el canal del protocolo ----------------------------------------------------------


def test_el_servidor_no_usa_print():
    arbol = ast.parse(SERVIDOR.read_text(encoding="utf-8"))
    llamadas = [n.func.id for n in ast.walk(arbol) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "print" not in llamadas


@pytest.mark.anyio
async def test_funciona_por_stdio_como_lo_lanza_un_cliente(base, auditoria):
    """Proceso aparte: si algo escribiera en stdout, el protocolo se rompería."""
    entorno = {"PRESUPUESTO_DB": str(base), "PRESUPUESTO_AUDITORIA": str(auditoria)}
    parametros = StdioServerParameters(command=sys.executable, args=[str(SERVIDOR)], env=entorno, cwd=str(REPO))
    async with Client(parametros, read_timeout_seconds=30) as cliente:
        resultado = await cliente.call_tool("consulta_sql", {"sql": "SELECT count(*) FROM categoria"})
    assert resultado.structured_content["filas"] == [[2]]
    assert _lineas(auditoria)[0]["herramienta"] == "consulta_sql"
