"""Crea la base SQLite de Presupuesto-DMC o la pone al día aplicando las migraciones de db/migraciones/.

Uso:
    poetry run python scripts/crear_db.py              # data/presupuesto.db o $PRESUPUESTO_DB
    poetry run python scripts/crear_db.py --ruta X.db  # otra ruta

Es seguro ejecutarlo varias veces: solo aplica las migraciones pendientes (ADR-0003), cada una en su
transacción, y no borra datos. Solo corre dentro del entorno de Poetry (.venv del proyecto); con el
Python del sistema termina con error.
"""

import argparse
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))  # al ejecutar scripts/crear_db.py directamente, para importar app/

from app.db import RUTA_POR_DEFECTO, conectar, ruta_db
from app.migraciones import ErrorMigracion, migrar, version_actual

__all__ = ["RUTA_POR_DEFECTO", "crear_db", "main", "ruta_db"]

VENV_POETRY = RAIZ / ".venv"  # poetry.toml: virtualenvs.in-project = true
COMANDO = "poetry run python scripts/crear_db.py"


@dataclass(frozen=True)
class EstadoDB:
    tablas: list[str]
    version: int  # PRAGMA user_version tras migrar
    aplicadas: list[int]  # migraciones aplicadas en esta ejecución


def en_entorno_poetry() -> bool:
    """True si el intérprete actual es el del .venv de Poetry de este proyecto."""
    actual = os.path.normcase(Path(sys.prefix).resolve())
    return actual == os.path.normcase(VENV_POETRY.resolve())


def crear_db(ruta: Path | str) -> EstadoDB:
    """Crea `ruta` si falta (y su carpeta), aplica las migraciones pendientes y devuelve el estado final.

    Usa la misma conexión que la API (app/db.py): foreign_keys y WAL activos.
    """
    conn = conectar(ruta)
    try:
        aplicadas = migrar(conn)
        tablas = [
            fila[0]
            for fila in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        return EstadoDB(tablas=tablas, version=version_actual(conn), aplicadas=aplicadas)
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    if not en_entorno_poetry():
        print(
            f"Este script debe ejecutarse con Poetry (intérprete actual: {sys.executable}).\n"
            f"Usa: {COMANDO}   (si es la primera vez: poetry install)",
            file=sys.stderr,
        )
        return 1

    parser = argparse.ArgumentParser(description="Crea o pone al día la base SQLite de Presupuesto-DMC.")
    parser.add_argument("--ruta", type=Path, help="ruta del archivo .db (por defecto: $PRESUPUESTO_DB o data/presupuesto.db)")
    args = parser.parse_args(argv)

    ruta = args.ruta or ruta_db()
    try:
        estado = crear_db(ruta)
    except (sqlite3.Error, OSError, ErrorMigracion) as error:
        print(f"Error al crear la base en {ruta}: {error}", file=sys.stderr)
        return 1

    print(f"Base lista en {ruta}")
    if estado.aplicadas:
        print(f"Migraciones aplicadas: {', '.join(f'{v:04d}' for v in estado.aplicadas)}")
    else:
        print("Sin migraciones pendientes")
    print(f"Versión del esquema: {estado.version}")
    print(f"Tablas: {', '.join(estado.tablas)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
