"""Pruebas de /presupuestos (app/presupuestos.py)."""

import pytest

from tests.conftest import crear_categoria, crear_presupuesto


def test_crear_presupuesto(cliente, ana):
    comida = crear_categoria(cliente, ana)
    respuesta = cliente.post(
        "/presupuestos", json={"categoria_id": comida, "mes": "2026-12", "limite": 500}, headers=ana
    )
    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert datos == {"id": datos["id"], "categoria_id": comida, "mes": "2026-12", "limite": "500.00", "estado": "abierto"}


def test_el_limite_se_guarda_en_centimos(cliente, ana, sql):
    crear_presupuesto(cliente, ana, crear_categoria(cliente, ana), "2026-12", "123.45")
    assert sql("SELECT limite FROM presupuesto") == [(12345,)]


def test_listar_y_filtrar_por_mes(cliente, ana):
    comida = crear_categoria(cliente, ana)
    crear_presupuesto(cliente, ana, comida, "2026-11", "100")
    crear_presupuesto(cliente, ana, comida, "2026-12", "200")
    assert [p["mes"] for p in cliente.get("/presupuestos", headers=ana).json()] == ["2026-12", "2026-11"]
    filtrados = cliente.get("/presupuestos", params={"mes": "2026-11"}, headers=ana).json()
    assert [p["limite"] for p in filtrados] == ["100.00"]


def test_mes_invalido_en_el_filtro_da_422(cliente, ana):
    assert cliente.get("/presupuestos", params={"mes": "2026-13"}, headers=ana).status_code == 422


def test_categoria_de_ingreso_da_422(cliente, ana):
    sueldo = crear_categoria(cliente, ana, "Sueldo", "ingreso")
    respuesta = cliente.post(
        "/presupuestos", json={"categoria_id": sueldo, "mes": "2026-12", "limite": "100"}, headers=ana
    )
    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == "Solo las categorías de gasto tienen presupuesto."


def test_categoria_inexistente_da_404(cliente, ana):
    respuesta = cliente.post("/presupuestos", json={"categoria_id": 999, "mes": "2026-12", "limite": "1"}, headers=ana)
    assert respuesta.status_code == 404


def test_presupuesto_repetido_para_la_misma_categoria_y_mes_da_409(cliente, ana):
    comida = crear_categoria(cliente, ana)
    crear_presupuesto(cliente, ana, comida, "2026-12", "100")
    respuesta = cliente.post(
        "/presupuestos", json={"categoria_id": comida, "mes": "2026-12", "limite": "300"}, headers=ana
    )
    assert respuesta.status_code == 409


@pytest.mark.parametrize(
    "cambio", [{"mes": "2026-13"}, {"mes": "2026-1"}, {"limite": 0}, {"limite": "1.001"}, {"categoria_id": 0}]
)
def test_presupuesto_invalido_da_422(cliente, ana, cambio):
    cuerpo = {"categoria_id": crear_categoria(cliente, ana), "mes": "2026-12", "limite": "100"} | cambio
    assert cliente.post("/presupuestos", json=cuerpo, headers=ana).status_code == 422


@pytest.mark.parametrize("metodo", ["get", "post"])
def test_sin_token_da_401(cliente, metodo):
    cuerpo = {"categoria_id": 1, "mes": "2026-12", "limite": "1"} if metodo == "post" else None
    assert cliente.request(metodo, "/presupuestos", json=cuerpo).status_code == 401


# --- Aislamiento entre usuarios ------------------------------------------------------


def test_un_usuario_no_ve_los_presupuestos_de_otro(cliente, ana, beto):
    crear_presupuesto(cliente, ana, crear_categoria(cliente, ana), "2026-12", "100")
    assert cliente.get("/presupuestos", headers=beto).json() == []


def test_no_se_puede_crear_un_presupuesto_sobre_la_categoria_de_otro(cliente, ana, beto, sql):
    comida_de_ana = crear_categoria(cliente, ana)
    respuesta = cliente.post(
        "/presupuestos", json={"categoria_id": comida_de_ana, "mes": "2026-12", "limite": "1"}, headers=beto
    )
    assert respuesta.status_code == 404  # no revela que la categoría existe
    assert sql("SELECT count(*) FROM presupuesto") == [(0,)]


def test_otro_usuario_puede_presupuestar_su_propia_categoria_el_mismo_mes(cliente, ana, beto):
    crear_presupuesto(cliente, ana, crear_categoria(cliente, ana), "2026-12", "100")
    crear_presupuesto(cliente, beto, crear_categoria(cliente, beto), "2026-12", "100")
