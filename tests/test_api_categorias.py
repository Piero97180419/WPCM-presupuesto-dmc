"""Pruebas de /categorias (app/categorias.py)."""

import pytest

from tests.conftest import crear_categoria


def test_crear_categoria(cliente, ana):
    respuesta = cliente.post("/categorias", json={"nombre": "Comida", "tipo": "gasto"}, headers=ana)
    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert datos == {"id": datos["id"], "nombre": "Comida", "tipo": "gasto", "estado": "activa"}


def test_listar_categorias_ordenadas_por_nombre(cliente, ana):
    crear_categoria(cliente, ana, "Transporte")
    crear_categoria(cliente, ana, "Comida")
    crear_categoria(cliente, ana, "Sueldo", "ingreso")
    nombres = [c["nombre"] for c in cliente.get("/categorias", headers=ana).json()]
    assert nombres == ["Comida", "Sueldo", "Transporte"]


@pytest.mark.parametrize(("tipo", "esperados"), [("gasto", ["Comida"]), ("ingreso", ["Sueldo"])])
def test_filtrar_por_tipo(cliente, ana, tipo, esperados):
    crear_categoria(cliente, ana, "Comida")
    crear_categoria(cliente, ana, "Sueldo", "ingreso")
    respuesta = cliente.get("/categorias", params={"tipo": tipo}, headers=ana)
    assert [c["nombre"] for c in respuesta.json()] == esperados


def test_tipo_invalido_en_el_filtro_da_422(cliente, ana):
    assert cliente.get("/categorias", params={"tipo": "ahorro"}, headers=ana).status_code == 422


def test_nombre_y_tipo_repetidos_dan_409(cliente, ana):
    crear_categoria(cliente, ana, "Comida")
    respuesta = cliente.post("/categorias", json={"nombre": "Comida", "tipo": "gasto"}, headers=ana)
    assert respuesta.status_code == 409


def test_mismo_nombre_con_otro_tipo_se_permite(cliente, ana):
    crear_categoria(cliente, ana, "Otros", "gasto")
    crear_categoria(cliente, ana, "Otros", "ingreso")


@pytest.mark.parametrize(
    "cuerpo", [{"nombre": "", "tipo": "gasto"}, {"nombre": "Comida", "tipo": "ahorro"}, {"nombre": "Comida"}]
)
def test_categoria_invalida_da_422(cliente, ana, cuerpo):
    assert cliente.post("/categorias", json=cuerpo, headers=ana).status_code == 422


@pytest.mark.parametrize(("metodo", "cuerpo"), [("get", None), ("post", {"nombre": "Comida", "tipo": "gasto"})])
def test_sin_token_da_401(cliente, metodo, cuerpo):
    assert cliente.request(metodo, "/categorias", json=cuerpo).status_code == 401


# --- Aislamiento entre usuarios ------------------------------------------------------


def test_un_usuario_no_ve_las_categorias_de_otro(cliente, ana, beto):
    crear_categoria(cliente, ana, "Comida")
    assert cliente.get("/categorias", headers=beto).json() == []
    assert len(cliente.get("/categorias", headers=ana).json()) == 1


def test_otro_usuario_puede_usar_el_mismo_nombre(cliente, ana, beto):
    crear_categoria(cliente, ana, "Comida")
    crear_categoria(cliente, beto, "Comida")


def test_no_se_puede_crear_una_categoria_a_nombre_de_otro(cliente, ana, beto, sql):
    [(beto_id,)] = sql("SELECT id FROM usuario WHERE nombre_usuario = 'beto'")
    cuerpo = {"nombre": "Comida", "tipo": "gasto", "usuario_id": beto_id}
    assert cliente.post("/categorias", json=cuerpo, headers=ana).status_code == 422
    assert cliente.get("/categorias", headers=beto).json() == []
