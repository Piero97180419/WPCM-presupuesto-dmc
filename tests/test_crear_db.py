"""Pruebas de scripts/crear_db.py. Todas usan tmp_path: nunca tocan data/."""

import sqlite3
import sys

from app.migraciones import listar_migraciones
from scripts.crear_db import (
    COMANDO,
    RUTA_POR_DEFECTO,
    crear_db,
    en_entorno_poetry,
    main,
    ruta_db,
)

TABLAS = ["categoria", "movimiento", "presupuesto", "sesion", "usuario"]
ULTIMA_VERSION = listar_migraciones()[-1].version


def test_crea_archivo_y_carpeta_con_todas_las_tablas(tmp_path):
    ruta = tmp_path / "nueva" / "carpeta" / "presupuesto.db"
    estado = crear_db(ruta)
    assert estado.tablas == TABLAS
    assert estado.version == ULTIMA_VERSION
    assert estado.aplicadas == list(range(1, ULTIMA_VERSION + 1))
    assert ruta.is_file()


def test_deja_la_base_en_modo_wal(tmp_path):
    ruta = tmp_path / "presupuesto.db"
    crear_db(ruta)
    conn = sqlite3.connect(ruta)
    assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    conn.close()


def test_ejecutarlo_de_nuevo_no_borra_datos(tmp_path):
    ruta = tmp_path / "presupuesto.db"
    crear_db(ruta)
    conn = sqlite3.connect(ruta)
    conn.execute("INSERT INTO usuario (nombre_usuario, hash_contrasena) VALUES (?, ?)", ("ana", "h"))
    conn.commit()
    conn.close()

    estado = crear_db(ruta)
    assert estado.tablas == TABLAS
    assert estado.aplicadas == []
    conn = sqlite3.connect(ruta)
    assert conn.execute("SELECT nombre_usuario FROM usuario").fetchall() == [("ana",)]
    conn.close()


def test_main_informa_migraciones_y_version(tmp_path, capsys):
    ruta = tmp_path / "presupuesto.db"
    assert main(["--ruta", str(ruta)]) == 0
    salida = capsys.readouterr().out
    assert "Migraciones aplicadas: 0001" in salida
    assert f"Versión del esquema: {ULTIMA_VERSION}" in salida

    assert main(["--ruta", str(ruta)]) == 0
    assert "Sin migraciones pendientes" in capsys.readouterr().out


def test_base_mas_nueva_que_el_codigo_devuelve_codigo_1(tmp_path, capsys):
    ruta = tmp_path / "presupuesto.db"
    conn = sqlite3.connect(ruta)
    conn.execute("PRAGMA user_version = 9999")
    conn.close()
    assert main(["--ruta", str(ruta)]) == 1
    assert "actualiza el código" in capsys.readouterr().err


def test_ruta_por_defecto_es_data_presupuesto_db(monkeypatch):
    monkeypatch.delenv("PRESUPUESTO_DB", raising=False)
    assert ruta_db() == RUTA_POR_DEFECTO
    assert RUTA_POR_DEFECTO.parts[-2:] == ("data", "presupuesto.db")


def test_respeta_variable_presupuesto_db(monkeypatch, tmp_path, capsys):
    ruta = tmp_path / "desde_env.db"
    monkeypatch.setenv("PRESUPUESTO_DB", str(ruta))
    assert main([]) == 0
    assert ruta.is_file()
    assert str(ruta) in capsys.readouterr().out


def test_opcion_ruta_tiene_prioridad(monkeypatch, tmp_path):
    monkeypatch.setenv("PRESUPUESTO_DB", str(tmp_path / "env.db"))
    ruta = tmp_path / "opcion.db"
    assert main(["--ruta", str(ruta)]) == 0
    assert ruta.is_file()
    assert not (tmp_path / "env.db").exists()


def test_las_pruebas_corren_en_el_entorno_de_poetry():
    # `poetry run pytest` usa el .venv del proyecto; si esto falla, se ejecutó pytest fuera de Poetry.
    assert en_entorno_poetry()


def test_fuera_de_poetry_no_crea_nada(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "python_del_sistema"))
    ruta = tmp_path / "presupuesto.db"
    assert main(["--ruta", str(ruta)]) == 1
    assert not ruta.exists()
    assert COMANDO in capsys.readouterr().err


def test_error_devuelve_codigo_1(tmp_path, capsys):
    carpeta = tmp_path / "es_una_carpeta.db"
    carpeta.mkdir()
    assert main(["--ruta", str(carpeta)]) == 1
    assert "Error al crear la base" in capsys.readouterr().err
