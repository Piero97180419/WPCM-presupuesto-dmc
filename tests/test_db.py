"""Pruebas de app/db.py. Todas usan tmp_path o :memory: (nunca tocan data/)."""

import sqlite3
import threading

import pytest

from app import db
from app.db import (
    RUTA_POR_DEFECTO,
    conectar,
    get_conn,
    inicializar,
    lectura,
    ruta_db,
    transaccion,
)
from app.migraciones import listar_migraciones, version_actual

ULTIMA_VERSION = listar_migraciones()[-1].version


@pytest.fixture
def ruta(tmp_path, monkeypatch):
    """Base migrada en un archivo temporal, apuntada por $PRESUPUESTO_DB."""
    ruta = tmp_path / "presupuesto.db"
    monkeypatch.setenv("PRESUPUESTO_DB", str(ruta))
    inicializar()
    return ruta


def _crear_usuario(conn, nombre="ana"):
    conn.execute("INSERT INTO usuario (nombre_usuario, hash_contrasena) VALUES (?, ?)", (nombre, "h"))


def _usuarios(ruta):
    otra = sqlite3.connect(ruta)
    try:
        return [fila[0] for fila in otra.execute("SELECT nombre_usuario FROM usuario ORDER BY id")]
    finally:
        otra.close()


# --- Ruta de la base -------------------------------------------------------------


def test_ruta_por_defecto_es_data_presupuesto_db(monkeypatch):
    monkeypatch.delenv("PRESUPUESTO_DB", raising=False)
    assert ruta_db() == RUTA_POR_DEFECTO
    assert RUTA_POR_DEFECTO.parts[-2:] == ("data", "presupuesto.db")


def test_respeta_variable_presupuesto_db(monkeypatch, tmp_path):
    monkeypatch.setenv("PRESUPUESTO_DB", str(tmp_path / "otra.db"))
    assert ruta_db() == tmp_path / "otra.db"


def test_acepta_memory_en_la_variable(monkeypatch):
    monkeypatch.setenv("PRESUPUESTO_DB", ":memory:")
    assert ruta_db() == ":memory:"


# --- conectar ----------------------------------------------------------------------


def test_conectar_crea_la_carpeta_y_configura_la_conexion(tmp_path):
    ruta = tmp_path / "nueva" / "carpeta" / "presupuesto.db"
    conn = conectar(ruta)
    try:
        assert ruta.is_file()
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.row_factory is sqlite3.Row
    finally:
        conn.close()


def test_conectar_en_memoria_no_crea_archivos(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    conn = conectar(":memory:")
    conn.close()
    assert list(tmp_path.iterdir()) == []


def test_sentencias_sueltas_se_confirman_solas(ruta):
    conn = conectar()
    try:
        _crear_usuario(conn)
        assert not conn.in_transaction
    finally:
        conn.close()
    assert _usuarios(ruta) == ["ana"]


def test_filas_se_leen_por_nombre_de_columna(ruta):
    conn = conectar()
    try:
        _crear_usuario(conn)
        fila = conn.execute("SELECT id, nombre_usuario FROM usuario").fetchone()
        assert fila["nombre_usuario"] == "ana"
    finally:
        conn.close()


def test_claves_foraneas_activas(ruta):
    conn = conectar()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO sesion (usuario_id, token_hash, expira_en) VALUES (?, ?, ?)",
                (999, "t", "2099-01-01T00:00:00Z"),
            )
    finally:
        conn.close()


def test_la_conexion_se_puede_usar_desde_otro_hilo(ruta):
    """FastAPI resuelve dependencias y endpoints síncronos en hilos que pueden ser distintos."""
    conn = conectar()
    errores = []

    def usar():
        try:
            _crear_usuario(conn)
        except sqlite3.Error as error:  # pragma: no cover - solo si falla
            errores.append(error)

    hilo = threading.Thread(target=usar)
    hilo.start()
    hilo.join()
    conn.close()
    assert errores == []
    assert _usuarios(ruta) == ["ana"]


# --- transaccion -------------------------------------------------------------------


def test_transaccion_confirma_todo_junto(ruta):
    conn = conectar()
    try:
        with transaccion(conn):
            _crear_usuario(conn, "ana")
            _crear_usuario(conn, "beto")
            assert conn.in_transaction
        assert not conn.in_transaction
    finally:
        conn.close()
    assert _usuarios(ruta) == ["ana", "beto"]


def test_transaccion_revierte_todo_si_hay_error(ruta):
    conn = conectar()
    try:
        with pytest.raises(sqlite3.IntegrityError), transaccion(conn):
            _crear_usuario(conn, "ana")
            _crear_usuario(conn, "ANA")  # nombre_usuario es UNIQUE sin distinguir mayúsculas
        assert not conn.in_transaction
    finally:
        conn.close()
    assert _usuarios(ruta) == []


def test_transaccion_revierte_con_excepciones_propias(ruta):
    conn = conectar()
    try:
        with pytest.raises(ValueError, match="presupuesto"), transaccion(conn):
            _crear_usuario(conn)
            raise ValueError("gasto supera el presupuesto")
    finally:
        conn.close()
    assert _usuarios(ruta) == []


def test_transaccion_toma_el_bloqueo_de_escritura_al_empezar(ruta):
    """BEGIN IMMEDIATE: mientras una transacción está abierta, otra no puede empezar a escribir."""
    primera = conectar()
    segunda = sqlite3.connect(ruta, timeout=0, isolation_level=None)
    try:
        with transaccion(primera):
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                segunda.execute("BEGIN IMMEDIATE")
            # Las lecturas siguen funcionando (WAL).
            assert segunda.execute("SELECT count(*) FROM usuario").fetchone() == (0,)
    finally:
        primera.close()
        segunda.close()


# --- inicializar -------------------------------------------------------------------


def test_inicializar_aplica_las_migraciones_una_sola_vez(tmp_path):
    ruta = tmp_path / "presupuesto.db"
    assert inicializar(ruta) == list(range(1, ULTIMA_VERSION + 1))
    assert inicializar(ruta) == []
    conn = conectar(ruta)
    try:
        assert version_actual(conn) == ULTIMA_VERSION
    finally:
        conn.close()


def test_inicializar_usa_presupuesto_db(ruta):
    assert ruta.is_file()
    assert inicializar() == []


# --- get_conn ----------------------------------------------------------------------


def test_get_conn_entrega_una_conexion_y_la_cierra(ruta):
    dependencia = get_conn()
    conn = next(dependencia)
    _crear_usuario(conn)
    with pytest.raises(StopIteration):
        next(dependencia)
    with pytest.raises(sqlite3.ProgrammingError):  # ya está cerrada
        conn.execute("SELECT 1")
    assert _usuarios(ruta) == ["ana"]


def test_get_conn_cierra_la_conexion_aunque_el_endpoint_falle(ruta):
    dependencia = get_conn()
    conn = next(dependencia)
    with pytest.raises(RuntimeError):
        dependencia.throw(RuntimeError("error en el endpoint"))
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_get_conn_usa_presupuesto_db(ruta, monkeypatch):
    abiertas = []
    original = db.conectar
    monkeypatch.setattr(db, "conectar", lambda ruta=None: abiertas.append(ruta_db()) or original(ruta))
    dependencia = get_conn()
    next(dependencia)
    dependencia.close()
    assert abiertas == [ruta]


# --- lectura ---------------------------------------------------------------------------


def test_lectura_ve_un_mismo_momento_aunque_otra_conexion_escriba(ruta):
    conn = conectar()
    otra = conectar()
    try:
        with lectura(conn):
            assert conn.execute("SELECT count(*) FROM usuario").fetchone()[0] == 0
            _crear_usuario(otra)  # no la bloquea: lectura no toma el bloqueo de escritura
            assert conn.execute("SELECT count(*) FROM usuario").fetchone()[0] == 0
        assert not conn.in_transaction
        assert conn.execute("SELECT count(*) FROM usuario").fetchone()[0] == 1
    finally:
        conn.close()
        otra.close()


def test_lectura_cierra_la_transaccion_aunque_haya_error(ruta):
    conn = conectar()
    try:
        with pytest.raises(RuntimeError), lectura(conn):
            conn.execute("SELECT 1")
            raise RuntimeError("error al armar la respuesta")
        assert not conn.in_transaction
    finally:
        conn.close()
