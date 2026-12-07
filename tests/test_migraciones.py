"""Pruebas del ejecutor de migraciones (app/migraciones.py, ADR-0003).

Usan bases en memoria o en tmp_path y carpetas de migraciones de prueba: nunca tocan data/.
"""

import re
import shutil
import sqlite3
from pathlib import Path

import pytest

from app import migraciones
from app.migraciones import (
    CARPETA_MIGRACIONES,
    MARCA_RECREA_TABLAS,
    ErrorMigracion,
    listar_migraciones,
    migrar,
    version_actual,
)

SCHEMA = Path(__file__).resolve().parents[1] / "db" / "schema.sql"
ULTIMA_VERSION = listar_migraciones()[-1].version


def _conectar(ruta=":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(ruta)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _esquema(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    """Objetos del esquema con su SQL normalizado: sin comentarios, comillas ni espacios repetidos.

    Se normaliza porque SQLite guarda el SQL original, pero lo cambia al renombrar (`"tabla"`), y quita
    `IF NOT EXISTS`. Así, una tabla recreada por una migración se compara con la de schema.sql.
    """
    objetos = {}
    for tipo, nombre, sql in conn.execute(
        "SELECT type, name, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
    ):
        sql = re.sub(r"--[^\n]*", "", sql or "").replace('"', "")
        objetos[nombre] = (tipo, re.sub(r"\s+", " ", sql).strip())
    return objetos


def _carpeta(tmp_path: Path, archivos: dict[str, str]) -> Path:
    carpeta = tmp_path / "migraciones"
    carpeta.mkdir()
    for nombre, sql in archivos.items():
        (carpeta / nombre).write_text(sql, encoding="utf-8")
    return carpeta


def _carpeta_con_reales(tmp_path: Path, extra: dict[str, str]) -> Path:
    """Copia las migraciones reales y agrega las de `extra` (para probar migraciones futuras)."""
    carpeta = tmp_path / "migraciones"
    shutil.copytree(CARPETA_MIGRACIONES, carpeta)
    for nombre, sql in extra.items():
        (carpeta / nombre).write_text(sql, encoding="utf-8")
    return carpeta


# --- Migraciones reales --------------------------------------------------------


def test_las_migraciones_reales_son_validas_y_empiezan_en_0001():
    reales = listar_migraciones()
    assert reales[0].nombre == "0001_inicial.sql"
    assert [m.version for m in reales] == list(range(1, len(reales) + 1))


def test_base_vacia_queda_en_la_ultima_version():
    conn = _conectar()
    assert migrar(conn) == list(range(1, ULTIMA_VERSION + 1))
    assert version_actual(conn) == ULTIMA_VERSION


def test_migrar_dos_veces_no_cambia_nada():
    conn = _conectar()
    migrar(conn)
    antes = _esquema(conn)
    assert migrar(conn) == []
    assert _esquema(conn) == antes
    assert version_actual(conn) == ULTIMA_VERSION


def test_las_migraciones_dan_el_mismo_esquema_que_schema_sql():
    """Si falla, actualiza db/schema.sql en el mismo cambio que agrega la migración."""
    migrada = _conectar()
    migrar(migrada)
    referencia = _conectar()
    referencia.executescript(SCHEMA.read_text(encoding="utf-8"))
    assert _esquema(migrada) == _esquema(referencia)


def test_deja_las_tablas_strict_y_las_claves_foraneas_activas():
    conn = _conectar()
    migrar(conn)
    strict = {fila[1] for fila in conn.execute("PRAGMA table_list") if fila[5]}
    assert {"usuario", "sesion", "categoria", "presupuesto", "movimiento"} <= strict
    assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)


def test_base_anterior_al_adr_pasa_a_version_1_sin_perder_datos(tmp_path):
    """Una base creada con el schema.sql de antes tiene las tablas, pero user_version = 0."""
    ruta = tmp_path / "vieja.db"
    conn = _conectar(ruta)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.execute("INSERT INTO usuario (nombre_usuario, hash_contrasena) VALUES (?, ?)", ("ana", "h"))
    conn.commit()
    assert version_actual(conn) == 0

    assert migrar(conn)[0] == 1
    assert version_actual(conn) == ULTIMA_VERSION
    assert conn.execute("SELECT nombre_usuario FROM usuario").fetchall() == [("ana",)]


def test_respeta_el_modo_de_transacciones_de_la_conexion():
    conn = _conectar()
    nivel = conn.isolation_level
    migrar(conn)
    assert conn.isolation_level == nivel


# --- Versiones y validaciones -------------------------------------------------


def test_base_mas_nueva_que_el_codigo_da_error():
    conn = _conectar()
    conn.execute("PRAGMA user_version = 9999")
    with pytest.raises(ErrorMigracion, match="actualiza el código"):
        migrar(conn)


def test_transaccion_abierta_da_error():
    conn = _conectar()
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.execute("INSERT INTO t VALUES (?)", (1,))  # abre transacción implícita
    with pytest.raises(ErrorMigracion, match="transacción abierta"):
        migrar(conn)


def test_sqlite_antiguo_da_error(monkeypatch):
    monkeypatch.setattr(migraciones.sqlite3, "sqlite_version_info", (3, 36, 0))
    with pytest.raises(ErrorMigracion, match="3.37.0"):
        migrar(_conectar())


def test_carpeta_inexistente_da_error(tmp_path):
    with pytest.raises(ErrorMigracion, match="no existe"):
        listar_migraciones(tmp_path / "no_existe")


@pytest.mark.parametrize(
    "archivos",
    [
        {"0001_a.sql": "", "0003_c.sql": ""},  # salto
        {"0001_a.sql": "", "0001_b.sql": ""},  # repetido
        {"0002_b.sql": ""},  # no empieza en 0001
    ],
)
def test_numeracion_invalida_da_error(tmp_path, archivos):
    with pytest.raises(ErrorMigracion, match="sin saltos ni repetidos"):
        listar_migraciones(_carpeta(tmp_path, archivos))


@pytest.mark.parametrize("nombre", ["1_corto.sql", "0001-guion.sql", "0001_Mayuscula.sql", "0001.sql"])
def test_nombre_invalido_da_error(tmp_path, nombre):
    with pytest.raises(ErrorMigracion, match="nombre de migración inválido"):
        listar_migraciones(_carpeta(tmp_path, {nombre: ""}))


@pytest.mark.parametrize(
    "sentencia",
    [
        "BEGIN;",
        "BEGIN TRANSACTION;",
        "begin immediate;",
        "COMMIT;",
        "END TRANSACTION;",
        "ROLLBACK;",
        "SAVEPOINT s;",
        "RELEASE s;",
        "PRAGMA user_version = 5;",
        "PRAGMA foreign_keys = OFF;",
    ],
)
def test_migracion_con_control_de_transaccion_es_rechazada(tmp_path, sentencia):
    carpeta = _carpeta(tmp_path, {"0001_a.sql": f"CREATE TABLE t (x INTEGER);\n{sentencia}\n"})
    with pytest.raises(ErrorMigracion, match="no puede incluir"):
        listar_migraciones(carpeta)


def test_se_permiten_triggers_y_punto_y_coma_en_textos_y_comentarios(tmp_path):
    carpeta = _carpeta(
        tmp_path,
        {
            "0001_a.sql": (
                "-- comentario con ; y COMMIT; dentro\n"
                "CREATE TABLE t (x TEXT NOT NULL DEFAULT 'a;b');\n"
                "CREATE TABLE log (x TEXT);\n"
                "CREATE TRIGGER tr AFTER INSERT ON t\n"
                "BEGIN\n"
                "    INSERT INTO log VALUES (new.x);\n"
                "    SELECT RAISE(ROLLBACK, 'no;') WHERE new.x = 'z';\n"
                "END;\n"
                "-- comentario final sin punto y coma"
            )
        },
    )
    conn = _conectar()
    assert migrar(conn, carpeta) == [1]
    conn.execute("INSERT INTO t DEFAULT VALUES")
    assert conn.execute("SELECT x FROM log").fetchall() == [("a;b",)]


# --- Atomicidad -----------------------------------------------------------------


def test_migracion_que_falla_se_revierte_completa(tmp_path):
    carpeta = _carpeta(
        tmp_path,
        {
            "0001_a.sql": "CREATE TABLE t (x INTEGER);",
            "0002_b.sql": "CREATE TABLE nueva (x INTEGER);\nINSERT INTO no_existe VALUES (1);",
        },
    )
    conn = _conectar()
    with pytest.raises(ErrorMigracion, match="0002_b.sql falló y se revirtió"):
        migrar(conn, carpeta)
    assert version_actual(conn) == 1
    tablas = {fila[0] for fila in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
    assert tablas == {"t"}
    assert not conn.in_transaction


def test_migracion_que_deja_claves_foraneas_rotas_se_revierte(tmp_path):
    carpeta = _carpeta(
        tmp_path,
        {
            "0001_a.sql": "CREATE TABLE padre (id INTEGER PRIMARY KEY);\n"
            "CREATE TABLE hijo (padre_id INTEGER REFERENCES padre (id));",
            "0002_b.sql": f"{MARCA_RECREA_TABLAS}\nINSERT INTO hijo VALUES (99);",
        },
    )
    conn = _conectar()
    with pytest.raises(ErrorMigracion, match="claves foráneas rotas en: hijo"):
        migrar(conn, carpeta)
    assert version_actual(conn) == 1
    assert conn.execute("SELECT count(*) FROM hijo").fetchone() == (0,)
    assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)  # se restaura aunque falle


def test_otro_proceso_ya_aplico_la_migracion(tmp_path, monkeypatch):
    """Si al obtener el bloqueo la base ya está en esa versión, no se vuelve a aplicar."""
    carpeta = _carpeta(tmp_path, {"0001_a.sql": "CREATE TABLE t (x INTEGER);"})
    ruta = tmp_path / "compartida.db"
    otro = _conectar(ruta)
    migrar(otro, carpeta)
    otro.close()

    conn = _conectar(ruta)
    monkeypatch.setattr(migraciones, "version_actual", lambda c: 0 if not c.in_transaction else 1)
    assert migrar(conn, carpeta) == []


# --- Recrear tablas (cambio de restricciones) -----------------------------------

RECREA_USUARIO = f"""{MARCA_RECREA_TABLAS}
-- Ejemplo: recrear usuario con un CHECK nuevo (nombre de al menos 3 caracteres).
CREATE TABLE usuario_nueva (
    id               INTEGER PRIMARY KEY,
    nombre_usuario   TEXT    NOT NULL COLLATE NOCASE UNIQUE
                             CHECK (length(trim(nombre_usuario)) >= 3),
    hash_contrasena  TEXT    NOT NULL,
    creado_en        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
) STRICT;
INSERT INTO usuario_nueva (id, nombre_usuario, hash_contrasena, creado_en)
    SELECT id, nombre_usuario, hash_contrasena, creado_en FROM usuario;
DROP TABLE usuario;
ALTER TABLE usuario_nueva RENAME TO usuario;
"""


def test_recrear_tabla_padre_conserva_las_filas_hijas(tmp_path):
    """Con foreign_keys activo, DROP TABLE usuario borraría en cascada sus sesiones."""
    carpeta = _carpeta_con_reales(tmp_path, {f"{ULTIMA_VERSION + 1:04d}_recrea_usuario.sql": RECREA_USUARIO})
    conn = _conectar()
    migrar(conn)  # solo las reales
    conn.execute("INSERT INTO usuario (nombre_usuario, hash_contrasena) VALUES (?, ?)", ("ana", "h"))
    conn.execute(
        "INSERT INTO sesion (usuario_id, token_hash, expira_en) VALUES (?, ?, ?)", (1, "t", "2099-01-01T00:00:00Z")
    )
    conn.commit()

    assert migrar(conn, carpeta) == [ULTIMA_VERSION + 1]
    assert conn.execute("SELECT usuario_id FROM sesion").fetchall() == [(1,)]
    assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)
    strict = {fila[1] for fila in conn.execute("PRAGMA table_list") if fila[5]}
    assert "usuario" in strict
    with pytest.raises(sqlite3.IntegrityError):  # el CHECK nuevo quedó activo
        conn.execute("INSERT INTO usuario (nombre_usuario, hash_contrasena) VALUES (?, ?)", ("al", "h"))
