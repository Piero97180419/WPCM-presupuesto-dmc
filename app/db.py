"""Acceso a datos: la única puerta a SQLite (docs/arquitectura.md, sección 3).

- `conectar()` abre una conexión con `foreign_keys = ON`, `journal_mode = WAL` y filas `sqlite3.Row`.
  Las conexiones están en modo autocommit: cada sentencia suelta se confirma sola.
- `transaccion(conn)` agrupa varias sentencias en un `BEGIN IMMEDIATE` (por ejemplo, validar el presupuesto
  e insertar el gasto) y las confirma juntas o las revierte juntas.
- `lectura(conn)` agrupa varias consultas en una transacción de solo lectura: todas ven la base en el mismo
  momento (por ejemplo, los totales y el detalle del resumen del mes).
- `inicializar()` aplica las migraciones pendientes (ADR-0003); `main.py` la llama al arrancar.
- `get_conn()` es la dependencia de FastAPI: una conexión por petición, que se cierra al terminar.

Ruta de la base: `$PRESUPUESTO_DB` si está definida; si no, `data/presupuesto.db`. Las pruebas de la API
la apuntan a un archivo en `tmp_path`. `:memory:` sirve solo para usar una única conexión de `conectar()`:
cada conexión a `:memory:` es una base distinta, así que no sirve con `inicializar()` ni con `get_conn()`.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.migraciones import migrar

RAIZ = Path(__file__).resolve().parents[1]
RUTA_POR_DEFECTO = RAIZ / "data" / "presupuesto.db"
ESPERA_BLOQUEO_SEGUNDOS = 5.0  # cuánto espera una escritura si otro usuario tiene el bloqueo de escritura
EN_MEMORIA = ":memory:"


def ruta_db() -> Path | str:
    """Ruta de la base: $PRESUPUESTO_DB si está definida; si no, data/presupuesto.db."""
    valor = os.environ.get("PRESUPUESTO_DB")
    if valor == EN_MEMORIA:
        return EN_MEMORIA
    return Path(valor) if valor else RUTA_POR_DEFECTO


def conectar(ruta: Path | str | None = None) -> sqlite3.Connection:
    """Abre una conexión configurada. Crea la carpeta de la base si no existe."""
    ruta = ruta_db() if ruta is None else ruta
    if ruta != EN_MEMORIA:
        Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        ruta,
        timeout=ESPERA_BLOQUEO_SEGUNDOS,
        isolation_level=None,  # autocommit: las transacciones se abren solo con transaccion()
        check_same_thread=False,  # FastAPI puede abrir la conexión en un hilo y usarla en otro
    )
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")  # SQLite las trae apagadas en cada conexión
        conn.execute("PRAGMA journal_mode = WAL")  # lecturas concurrentes mientras otro usuario escribe
    except Exception:
        conn.close()
        raise
    return conn


@contextmanager
def transaccion(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """`BEGIN IMMEDIATE ... COMMIT`; si el bloque lanza una excepción, ROLLBACK y la vuelve a lanzar.

    IMMEDIATE toma el bloqueo de escritura al empezar: dos peticiones que leen y luego escriben (por
    ejemplo, dos gastos contra el mismo presupuesto) no pueden intercalarse.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


@contextmanager
def lectura(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Transacción de lectura (`BEGIN` diferido): con WAL, todas las consultas del bloque ven el mismo estado
    de la base aunque otra conexión escriba mientras tanto. No toma el bloqueo de escritura."""
    conn.execute("BEGIN")
    try:
        yield conn
    finally:
        if conn.in_transaction:
            conn.execute("COMMIT")  # solo hubo lecturas: no confirma nada, cierra el snapshot


def inicializar(ruta: Path | str | None = None) -> list[int]:
    """Aplica las migraciones pendientes a la base. Devuelve las versiones aplicadas."""
    conn = conectar(ruta)
    try:
        return migrar(conn)
    finally:
        conn.close()


def get_conn() -> Iterator[sqlite3.Connection]:
    """Dependencia de FastAPI (`Depends(get_conn)`): una conexión por petición, cerrada al terminar."""
    conn = conectar()
    try:
        yield conn
    finally:
        conn.close()
