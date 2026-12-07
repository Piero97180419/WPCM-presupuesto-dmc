"""Verifica que db/schema.sql se aplica en SQLite y hace cumplir las reglas del modelo.

Cada prueba usa una base en memoria nueva: no toca data/ ni ningún archivo real.
Todo el SQL es fijo y parametrizado (regla de AGENTS.md).
"""

import sqlite3
from pathlib import Path

import pytest

SCHEMA = Path(__file__).resolve().parents[1] / "db" / "schema.sql"

TABLAS = {"usuario", "sesion", "categoria", "presupuesto", "movimiento"}
INDICES = {"ix_sesion_usuario", "ix_movimiento_usuario_fecha", "ix_movimiento_categoria_fecha"}

INS_USUARIO = "INSERT INTO usuario (nombre_usuario, hash_contrasena) VALUES (:nombre_usuario, :hash_contrasena)"
INS_SESION = (
    "INSERT INTO sesion (usuario_id, token_hash, expira_en) VALUES (:usuario_id, :token_hash, :expira_en)"
)
INS_CATEGORIA = (
    "INSERT INTO categoria (usuario_id, nombre, tipo, estado) VALUES (:usuario_id, :nombre, :tipo, :estado)"
)
INS_PRESUPUESTO = (
    "INSERT INTO presupuesto (usuario_id, categoria_id, tipo_categoria, mes, limite, estado) "
    "VALUES (:usuario_id, :categoria_id, :tipo_categoria, :mes, :limite, :estado)"
)
INS_MOVIMIENTO = (
    "INSERT INTO movimiento (usuario_id, categoria_id, tipo, monto, fecha, descripcion, estado) "
    "VALUES (:usuario_id, :categoria_id, :tipo, :monto, :fecha, :descripcion, :estado)"
)

# Ids de los datos base que crea el fixture `conn`.
ANA, BETO = 1, 2
SUELDO_ANA, COMIDA_ANA, COMIDA_BETO = 1, 2, 3

# Filas válidas de referencia; cada caso cambia solo lo que quiere probar con `|`.
USUARIO = {"nombre_usuario": "carla", "hash_contrasena": "h"}
SESION = {"usuario_id": ANA, "token_hash": "t", "expira_en": "2099-01-01T00:00:00Z"}
CATEGORIA = {"usuario_id": ANA, "nombre": "Transporte", "tipo": "gasto", "estado": "activa"}
PRESUPUESTO = {
    "usuario_id": ANA,
    "categoria_id": COMIDA_ANA,
    "tipo_categoria": "gasto",
    "mes": "2027-01",
    "limite": 100,
    "estado": "abierto",
}
GASTO = {
    "usuario_id": ANA,
    "categoria_id": COMIDA_ANA,
    "tipo": "gasto",
    "monto": 10,
    "fecha": "2026-12-02",
    "descripcion": None,
    "estado": "registrado",
}


def _conectar() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    return conn


@pytest.fixture
def conn():
    """Base con dos usuarios, sus categorías, un presupuesto y dos movimientos de Ana."""
    conn = _conectar()
    conn.execute(INS_USUARIO, USUARIO | {"nombre_usuario": "ana"})
    conn.execute(INS_USUARIO, USUARIO | {"nombre_usuario": "beto"})
    conn.execute(INS_CATEGORIA, CATEGORIA | {"nombre": "Sueldo", "tipo": "ingreso"})
    conn.execute(INS_CATEGORIA, CATEGORIA | {"nombre": "Comida"})
    conn.execute(INS_CATEGORIA, CATEGORIA | {"usuario_id": BETO, "nombre": "Comida"})
    conn.execute(INS_PRESUPUESTO, PRESUPUESTO | {"mes": "2026-12", "limite": 50_000})
    conn.execute(
        INS_MOVIMIENTO,
        GASTO | {"categoria_id": SUELDO_ANA, "tipo": "ingreso", "monto": 300_000, "fecha": "2026-12-01"},
    )
    conn.execute(INS_MOVIMIENTO, GASTO | {"monto": 2_000})
    yield conn
    conn.close()


# --- El esquema se aplica correctamente ------------------------------------


def test_crea_todas_las_tablas_e_indices():
    conn = _conectar()
    objetos = dict(conn.execute("SELECT name, type FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
    assert {n for n, t in objetos.items() if t == "table"} == TABLAS
    assert {n for n, t in objetos.items() if t == "index"} == INDICES


def test_todas_las_tablas_son_strict():
    conn = _conectar()
    strict = {fila[1] for fila in conn.execute("PRAGMA table_list") if fila[5]}
    assert TABLAS <= strict


def test_se_puede_aplicar_dos_veces():
    conn = _conectar()
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))


def test_valores_por_defecto():
    conn = _conectar()
    conn.execute("INSERT INTO usuario (nombre_usuario, hash_contrasena) VALUES (?, ?)", ("ana", "h"))
    conn.execute("INSERT INTO categoria (usuario_id, nombre, tipo) VALUES (?, ?, ?)", (1, "Comida", "gasto"))
    conn.execute(
        "INSERT INTO presupuesto (usuario_id, categoria_id, mes, limite) VALUES (?, ?, ?, ?)",
        (1, 1, "2026-12", 100),
    )
    conn.execute(
        "INSERT INTO movimiento (usuario_id, categoria_id, tipo, monto, fecha) VALUES (?, ?, ?, ?, ?)",
        (1, 1, "gasto", 10, "2026-12-02"),
    )

    assert conn.execute("SELECT estado FROM categoria").fetchone() == ("activa",)
    assert conn.execute("SELECT tipo_categoria, estado FROM presupuesto").fetchone() == ("gasto", "abierto")
    estado, creado_en = conn.execute("SELECT estado, creado_en FROM movimiento").fetchone()
    assert estado == "registrado"
    assert creado_en.endswith("Z")


# --- Datos válidos se aceptan ---------------------------------------------

ACEPTADOS = {
    "gasto en 29 de febrero bisiesto": (INS_MOVIMIENTO, GASTO | {"fecha": "2028-02-29"}),
    "movimiento con descripcion": (INS_MOVIMIENTO, GASTO | {"descripcion": "almuerzo"}),
    "movimiento anulado": (INS_MOVIMIENTO, GASTO | {"estado": "anulado"}),
    "presupuesto de otro mes": (INS_PRESUPUESTO, PRESUPUESTO),
    "mismo mes y categoria pero otro usuario": (
        INS_PRESUPUESTO,
        PRESUPUESTO | {"usuario_id": BETO, "categoria_id": COMIDA_BETO, "mes": "2026-12"},
    ),
    "categoria con nombre de otro usuario": (INS_CATEGORIA, CATEGORIA | {"usuario_id": BETO, "nombre": "Sueldo"}),
    "mismo nombre con otro tipo": (INS_CATEGORIA, CATEGORIA | {"nombre": "Comida", "tipo": "ingreso"}),
    "categoria inactiva": (INS_CATEGORIA, CATEGORIA | {"estado": "inactiva"}),
    "sesion vigente": (INS_SESION, SESION),
}


@pytest.mark.parametrize(("sql", "valores"), ACEPTADOS.values(), ids=ACEPTADOS.keys())
def test_acepta_datos_validos(conn, sql, valores):
    conn.execute(sql, valores)


# --- Datos inválidos se rechazan ------------------------------------------

RECHAZOS = {
    # usuario
    "usuario repetido con otras mayusculas": (INS_USUARIO, USUARIO | {"nombre_usuario": "ANA"}),
    "usuario vacio": (INS_USUARIO, USUARIO | {"nombre_usuario": "   "}),
    "usuario sin hash": (INS_USUARIO, USUARIO | {"hash_contrasena": None}),
    # sesion
    "sesion ya vencida": (INS_SESION, SESION | {"expira_en": "2000-01-01T00:00:00Z"}),
    "sesion de usuario inexistente": (INS_SESION, SESION | {"usuario_id": 99}),
    "token repetido": (INS_SESION, SESION),  # la prueba lo inserta dos veces
    # categoria
    "categoria de tipo invalido": (INS_CATEGORIA, CATEGORIA | {"tipo": "otro"}),
    "categoria duplicada": (INS_CATEGORIA, CATEGORIA | {"nombre": "Comida"}),
    "categoria sin nombre": (INS_CATEGORIA, CATEGORIA | {"nombre": ""}),
    "categoria con estado invalido": (INS_CATEGORIA, CATEGORIA | {"estado": "borrada"}),
    "categoria de usuario inexistente": (INS_CATEGORIA, CATEGORIA | {"usuario_id": 99}),
    # movimiento
    "monto cero": (INS_MOVIMIENTO, GASTO | {"monto": 0}),
    "monto negativo": (INS_MOVIMIENTO, GASTO | {"monto": -5}),
    "monto con decimales (STRICT)": (INS_MOVIMIENTO, GASTO | {"monto": 10.5}),
    "monto en texto (STRICT)": (INS_MOVIMIENTO, GASTO | {"monto": "abc"}),
    "fecha inexistente": (INS_MOVIMIENTO, GASTO | {"fecha": "2026-02-30"}),
    "fecha con mes 13": (INS_MOVIMIENTO, GASTO | {"fecha": "2026-13-01"}),
    "fecha en texto libre": (INS_MOVIMIENTO, GASTO | {"fecha": "ayer"}),
    "fecha con otro formato": (INS_MOVIMIENTO, GASTO | {"fecha": "02/12/2026"}),
    "tipo de movimiento invalido": (INS_MOVIMIENTO, GASTO | {"tipo": "transferencia"}),
    "estado de movimiento invalido": (INS_MOVIMIENTO, GASTO | {"estado": "borrado"}),
    "gasto en categoria de ingreso": (INS_MOVIMIENTO, GASTO | {"categoria_id": SUELDO_ANA}),
    "ingreso en categoria de gasto": (INS_MOVIMIENTO, GASTO | {"tipo": "ingreso"}),
    "movimiento en categoria de otro usuario": (INS_MOVIMIENTO, GASTO | {"categoria_id": COMIDA_BETO}),
    "movimiento en categoria inexistente": (INS_MOVIMIENTO, GASTO | {"categoria_id": 99}),
    # presupuesto
    "presupuesto duplicado": (INS_PRESUPUESTO, PRESUPUESTO | {"mes": "2026-12"}),
    "presupuesto en categoria de ingreso": (INS_PRESUPUESTO, PRESUPUESTO | {"categoria_id": SUELDO_ANA}),
    "presupuesto en categoria de otro usuario": (INS_PRESUPUESTO, PRESUPUESTO | {"categoria_id": COMIDA_BETO}),
    "presupuesto con tipo_categoria ingreso": (INS_PRESUPUESTO, PRESUPUESTO | {"tipo_categoria": "ingreso"}),
    "limite cero": (INS_PRESUPUESTO, PRESUPUESTO | {"limite": 0}),
    "mes 13": (INS_PRESUPUESTO, PRESUPUESTO | {"mes": "2026-13"}),
    "mes sin cero inicial": (INS_PRESUPUESTO, PRESUPUESTO | {"mes": "2027-1"}),
    "mes con dia": (INS_PRESUPUESTO, PRESUPUESTO | {"mes": "2027-01-01"}),
    "mes en texto libre": (INS_PRESUPUESTO, PRESUPUESTO | {"mes": "enero"}),
    "presupuesto con estado invalido": (INS_PRESUPUESTO, PRESUPUESTO | {"estado": "pausado"}),
}


@pytest.mark.parametrize(("sql", "valores"), RECHAZOS.values(), ids=RECHAZOS.keys())
def test_rechaza_datos_invalidos(conn, sql, valores):
    if sql is INS_SESION and valores == SESION:
        conn.execute(sql, valores)  # primera inserción, válida, del token repetido
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, valores)


def test_borrar_usuario_borra_sus_sesiones():
    conn = _conectar()
    conn.execute(INS_USUARIO, USUARIO)
    conn.execute(INS_SESION, SESION)
    conn.execute("DELETE FROM usuario WHERE id = ?", (1,))
    assert conn.execute("SELECT COUNT(*) FROM sesion").fetchone() == (0,)


def test_no_se_borra_categoria_con_movimientos(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM categoria WHERE id = ?", (COMIDA_ANA,))


def test_no_quedan_claves_foraneas_rotas(conn):
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


# --- Consultas que usará la API --------------------------------------------

SALDO_DEL_MES = (
    "SELECT COALESCE(SUM(CASE tipo WHEN 'ingreso' THEN monto ELSE -monto END), 0) "
    "FROM movimiento WHERE usuario_id = ? AND estado = 'registrado' AND fecha BETWEEN ? AND ?"
)
GASTO_DE_CATEGORIA = (
    "SELECT COALESCE(SUM(monto), 0) FROM movimiento "
    "WHERE categoria_id = ? AND estado = 'registrado' AND fecha BETWEEN ? AND ?"
)
PLAN_SALDO_DEL_MES = (
    "EXPLAIN QUERY PLAN SELECT COALESCE(SUM(CASE tipo WHEN 'ingreso' THEN monto ELSE -monto END), 0) "
    "FROM movimiento WHERE usuario_id = ? AND estado = 'registrado' AND fecha BETWEEN ? AND ?"
)
PLAN_GASTO_DE_CATEGORIA = (
    "EXPLAIN QUERY PLAN SELECT COALESCE(SUM(monto), 0) FROM movimiento "
    "WHERE categoria_id = ? AND estado = 'registrado' AND fecha BETWEEN ? AND ?"
)
DICIEMBRE = ("2026-12-01", "2026-12-31")


def test_saldo_del_mes_excluye_anulados_otros_meses_y_otros_usuarios(conn):
    conn.execute(INS_MOVIMIENTO, GASTO | {"monto": 5_000, "estado": "anulado"})
    conn.execute(INS_MOVIMIENTO, GASTO | {"fecha": "2027-01-01"})
    conn.execute(INS_MOVIMIENTO, GASTO | {"usuario_id": BETO, "categoria_id": COMIDA_BETO, "monto": 999})
    assert conn.execute(SALDO_DEL_MES, (ANA, *DICIEMBRE)).fetchone() == (300_000 - 2_000,)


def test_saldo_de_mes_sin_movimientos_es_cero(conn):
    assert conn.execute(SALDO_DEL_MES, (BETO, *DICIEMBRE)).fetchone() == (0,)


def test_gasto_de_categoria(conn):
    conn.execute(INS_MOVIMIENTO, GASTO | {"monto": 500})
    assert conn.execute(GASTO_DE_CATEGORIA, (COMIDA_ANA, *DICIEMBRE)).fetchone() == (2_500,)


def _plan(conn: sqlite3.Connection, consulta: str, parametros: tuple) -> str:
    return " ".join(fila[3] for fila in conn.execute(consulta, parametros))


def test_saldo_del_mes_usa_indice(conn):
    assert "ix_movimiento_usuario_fecha" in _plan(conn, PLAN_SALDO_DEL_MES, (ANA, *DICIEMBRE))


def test_gasto_de_categoria_usa_indice(conn):
    assert "ix_movimiento_categoria_fecha" in _plan(conn, PLAN_GASTO_DE_CATEGORIA, (COMIDA_ANA, *DICIEMBRE))
