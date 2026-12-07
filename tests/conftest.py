"""Fixtures compartidas de las pruebas de la API.

Cada prueba usa su propia base en tmp_path (apuntada por $PRESUPUESTO_DB): nunca toca data/.
"""

import sqlite3

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app import usuarios
from app.limites import LimitadorDePeticiones
from app.main import app

CONTRASENA = "una-clave-larga"


@pytest.fixture
def ruta_db(tmp_path, monkeypatch):
    ruta = tmp_path / "api.db"
    monkeypatch.setenv("PRESUPUESTO_DB", str(ruta))
    return ruta


@pytest.fixture
def cliente(ruta_db, monkeypatch):
    """Cliente de la API con la base ya migrada (el `with` ejecuta el arranque de main.py)."""
    # Argon2id con parámetros mínimos: las pruebas no necesitan un hash lento.
    monkeypatch.setattr(usuarios, "_hasher", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
    # Límite de peticiones (ADR-0004) con la cuenta en cero: cada prueba empieza sin peticiones previas.
    monkeypatch.setattr(usuarios, "_limitador", LimitadorDePeticiones())
    with TestClient(app) as cliente:
        yield cliente


@pytest.fixture
def sql(ruta_db):
    """Ejecuta SQL directo sobre la base de la prueba, para preparar estados que la API aún no expone."""

    def ejecutar(sentencia: str, parametros: tuple = ()) -> list[tuple]:
        conn = sqlite3.connect(ruta_db)
        try:
            with conn:
                return conn.execute(sentencia, parametros).fetchall()
        finally:
            conn.close()

    return ejecutar


def registrar_y_entrar(cliente: TestClient, nombre: str) -> dict[str, str]:
    """Registra al usuario, inicia sesión y devuelve las cabeceras con su token."""
    assert cliente.post("/usuarios", json={"nombre_usuario": nombre, "contrasena": CONTRASENA}).status_code == 201
    respuesta = cliente.post("/sesiones", json={"nombre_usuario": nombre, "contrasena": CONTRASENA})
    assert respuesta.status_code == 201
    return {"Authorization": f"Bearer {respuesta.json()['token']}"}


@pytest.fixture
def ana(cliente):
    return registrar_y_entrar(cliente, "ana")


@pytest.fixture
def beto(cliente):
    return registrar_y_entrar(cliente, "beto")


def crear_categoria(cliente: TestClient, cabeceras: dict, nombre: str = "Comida", tipo: str = "gasto") -> int:
    respuesta = cliente.post("/categorias", json={"nombre": nombre, "tipo": tipo}, headers=cabeceras)
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()["id"]


def crear_presupuesto(cliente: TestClient, cabeceras: dict, categoria_id: int, mes: str, limite: str) -> dict:
    respuesta = cliente.post(
        "/presupuestos", json={"categoria_id": categoria_id, "mes": mes, "limite": limite}, headers=cabeceras
    )
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


def registrar_movimiento(cliente: TestClient, cabeceras: dict, **campos):
    """POST /movimientos; por defecto un gasto de 10.00 el 2026-12-06. Devuelve la respuesta."""
    cuerpo = {"tipo": "gasto", "monto": "10.00", "fecha": "2026-12-06"} | campos
    return cliente.post("/movimientos", json=cuerpo, headers=cabeceras)
