"""Ejecutor de migraciones del esquema SQLite (ADR-0003).

Aplica en orden los archivos `db/migraciones/NNNN_descripcion.sql` cuyo número sea mayor que
`PRAGMA user_version`. Cada migración corre en su propia transacción `BEGIN IMMEDIATE` y, en esa misma
transacción, deja `user_version = NNNN`; si algo falla, se revierte completa.

Solo usa la biblioteca estándar (`sqlite3`). Espera una conexión con el control de transacciones por
defecto de `sqlite3` (sin `autocommit=False`) y sin transacción abierta.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

CARPETA_MIGRACIONES = Path(__file__).resolve().parents[1] / "db" / "migraciones"
SQLITE_MINIMO = (3, 37, 0)  # tablas STRICT

MARCA_RECREA_TABLAS = "-- migracion: recrea-tablas"
_NOMBRE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
# Sentencias que una migración no puede traer: la transacción y user_version los maneja el ejecutor, y
# PRAGMA foreign_keys no tiene efecto dentro de una transacción (se usa la marca de recrear tablas).
# No se prohíben BEGIN/END sueltos ni RAISE(ROLLBACK, ...): son parte de la sintaxis de los triggers.
_PROHIBIDAS = re.compile(
    r"^\s*(?:BEGIN\s*;|BEGIN\s+(?:DEFERRED|IMMEDIATE|EXCLUSIVE|TRANSACTION)\b|COMMIT\b|END\s+TRANSACTION\b"
    r"|ROLLBACK\b|SAVEPOINT\b|RELEASE\b|PRAGMA\s+(?:user_version|foreign_keys)\b)",
    re.IGNORECASE | re.MULTILINE,
)


class ErrorMigracion(RuntimeError):
    """La carpeta de migraciones es inválida o una migración no se pudo aplicar."""


@dataclass(frozen=True)
class Migracion:
    version: int
    nombre: str
    sql: str
    recrea_tablas: bool  # primera línea = MARCA_RECREA_TABLAS: se apaga foreign_keys mientras corre


def listar_migraciones(carpeta: Path = CARPETA_MIGRACIONES) -> list[Migracion]:
    """Lee y valida las migraciones de `carpeta`, ordenadas por versión (1, 2, 3, ... sin saltos)."""
    if not carpeta.is_dir():
        raise ErrorMigracion(f"no existe la carpeta de migraciones: {carpeta}")

    migraciones = []
    for ruta in sorted(carpeta.glob("*.sql")):
        coincide = _NOMBRE.match(ruta.name)
        if not coincide:
            raise ErrorMigracion(f"nombre de migración inválido: {ruta.name} (se espera NNNN_descripcion.sql)")
        sql = ruta.read_text(encoding="utf-8")
        prohibida = _PROHIBIDAS.search(sql)
        if prohibida:
            raise ErrorMigracion(
                f"{ruta.name}: no puede incluir '{prohibida.group(0).strip()}'. "
                "La transacción, user_version y foreign_keys los maneja el ejecutor (ADR-0003)."
            )
        migraciones.append(
            Migracion(
                version=int(coincide.group(1)),
                nombre=ruta.name,
                sql=sql,
                recrea_tablas=sql.lstrip().startswith(MARCA_RECREA_TABLAS),
            )
        )

    versiones = [m.version for m in migraciones]
    if versiones != list(range(1, len(versiones) + 1)):
        nombres = ", ".join(m.nombre for m in migraciones)
        raise ErrorMigracion(f"las migraciones deben numerarse 0001, 0002, ... sin saltos ni repetidos: {nombres}")
    return migraciones


def version_actual(conn: sqlite3.Connection) -> int:
    """Versión del esquema guardada en la base (0 en una base nueva)."""
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrar(conn: sqlite3.Connection, carpeta: Path = CARPETA_MIGRACIONES) -> list[int]:
    """Pone la base al día. Devuelve las versiones aplicadas, o una lista vacía si ya estaba al día."""
    if sqlite3.sqlite_version_info < SQLITE_MINIMO:
        minimo = ".".join(map(str, SQLITE_MINIMO))
        raise ErrorMigracion(f"se necesita SQLite >= {minimo} (tablas STRICT); hay {sqlite3.sqlite_version}")

    migraciones = listar_migraciones(carpeta)
    ultima = migraciones[-1].version if migraciones else 0
    actual = version_actual(conn)
    if actual > ultima:
        raise ErrorMigracion(
            f"la base está en la versión {actual}, pero el código solo conoce hasta la {ultima}: actualiza el código"
        )
    if conn.in_transaction:
        raise ErrorMigracion("hay una transacción abierta: confírmala o reviértela antes de migrar")

    aislamiento = conn.isolation_level
    conn.isolation_level = None  # el ejecutor emite BEGIN/COMMIT; sqlite3 no abre transacciones por su cuenta
    try:
        return [m.version for m in migraciones if m.version > actual and _aplicar(conn, m)]
    finally:
        conn.isolation_level = aislamiento


def _aplicar(conn: sqlite3.Connection, migracion: Migracion) -> bool:
    """Aplica una migración en su transacción. False si otro proceso ya la había aplicado."""
    claves_foraneas = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    if migracion.recrea_tablas:
        # Fuera de la transacción: dentro, SQLite ignora este pragma. Sin esto, DROP TABLE de una tabla
        # padre borraría en cascada (o rechazaría) las filas hijas mientras se recrea.
        conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if version_actual(conn) >= migracion.version:  # otro proceso la aplicó mientras esperábamos
                conn.execute("ROLLBACK")
                return False
            for sentencia in _sentencias(migracion.sql):
                conn.execute(sentencia)
            if not conn.in_transaction:
                raise ErrorMigracion(f"{migracion.nombre} cerró la transacción por su cuenta")
            rotas = conn.execute("PRAGMA foreign_key_check").fetchall()
            if rotas:
                tablas = sorted({fila[0] for fila in rotas})
                raise ErrorMigracion(f"{migracion.nombre} deja claves foráneas rotas en: {', '.join(tablas)}")
            # Única sentencia armada como texto (excepción documentada en AGENTS.md §4): PRAGMA no acepta
            # parámetros "?", y la versión es un int validado con el nombre del archivo, no un dato de usuario.
            conn.execute(f"PRAGMA user_version = {int(migracion.version)}")
            conn.execute("COMMIT")
        except Exception as error:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if isinstance(error, ErrorMigracion):
                raise
            raise ErrorMigracion(f"{migracion.nombre} falló y se revirtió: {error}") from error
    finally:
        if migracion.recrea_tablas and claves_foraneas:
            conn.execute("PRAGMA foreign_keys = ON")
    return True


def _sentencias(sql: str) -> list[str]:
    """Separa un script en sentencias usando `sqlite3.complete_statement`.

    Respeta los ';' dentro de textos, comentarios y cuerpos de triggers. No se usa `executescript`
    porque confirma (COMMIT) cualquier transacción abierta antes de ejecutar.
    """
    sentencias, actual = [], ""
    partes = sql.split(";")
    for i, parte in enumerate(partes):
        actual += parte
        if i < len(partes) - 1:
            actual += ";"
            if sqlite3.complete_statement(actual):
                sentencias.append(actual)
                actual = ""
    if actual.strip():
        sentencias.append(actual)  # resto sin ';' final (normalmente solo comentarios)
    return sentencias
