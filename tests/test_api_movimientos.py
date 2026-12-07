"""Pruebas de /movimientos (app/movimientos.py)."""

import pytest

from app.movimientos import rango_del_mes
from tests.conftest import crear_categoria, crear_presupuesto, registrar_movimiento


@pytest.fixture
def comida(cliente, ana):
    return crear_categoria(cliente, ana, "Comida", "gasto")


@pytest.fixture
def sueldo(cliente, ana):
    return crear_categoria(cliente, ana, "Sueldo", "ingreso")


@pytest.mark.parametrize(
    ("mes", "rango"),
    [("2026-12", ("2026-12-01", "2027-01-01")), ("2026-01", ("2026-01-01", "2026-02-01"))],
)
def test_rango_del_mes(mes, rango):
    assert rango_del_mes(mes) == rango


def test_registrar_gasto(cliente, ana, comida):
    respuesta = registrar_movimiento(cliente, ana, categoria_id=comida, monto="12.5", descripcion=" Almuerzo ")
    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert datos["monto"] == "12.50"
    assert datos["tipo"] == "gasto"
    assert datos["descripcion"] == "Almuerzo"
    assert datos["estado"] == "registrado"
    assert "usuario_id" not in datos


def test_registrar_ingreso_y_el_monto_se_guarda_en_centimos(cliente, ana, sueldo, sql):
    respuesta = registrar_movimiento(cliente, ana, categoria_id=sueldo, tipo="ingreso", monto="3000.10")
    assert respuesta.status_code == 201
    assert sql("SELECT monto FROM movimiento") == [(300010,)]


def test_listar_del_mas_reciente_al_mas_antiguo_y_filtrar_por_mes(cliente, ana, comida):
    for fecha in ["2026-11-30", "2026-12-01", "2026-12-31", "2027-01-01"]:
        registrar_movimiento(cliente, ana, categoria_id=comida, fecha=fecha)
    todas = [m["fecha"] for m in cliente.get("/movimientos", headers=ana).json()]
    assert todas == ["2027-01-01", "2026-12-31", "2026-12-01", "2026-11-30"]
    diciembre = cliente.get("/movimientos", params={"mes": "2026-12"}, headers=ana).json()
    assert [m["fecha"] for m in diciembre] == ["2026-12-31", "2026-12-01"]


def test_categoria_inexistente_da_404(cliente, ana):
    assert registrar_movimiento(cliente, ana, categoria_id=999).status_code == 404


def test_tipo_distinto_al_de_la_categoria_da_422(cliente, ana, sueldo):
    respuesta = registrar_movimiento(cliente, ana, categoria_id=sueldo, tipo="gasto")
    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == "La categoría es de tipo 'ingreso'."


def test_categoria_inactiva_da_422(cliente, ana, comida, sql):
    sql("UPDATE categoria SET estado = 'inactiva' WHERE id = ?", (comida,))
    respuesta = registrar_movimiento(cliente, ana, categoria_id=comida)
    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == "La categoría está inactiva."


@pytest.mark.parametrize(
    "cambio", [{"monto": 0}, {"monto": "-5"}, {"monto": "1.999"}, {"fecha": "2026-02-30"}, {"tipo": "ahorro"}]
)
def test_movimiento_invalido_da_422(cliente, ana, comida, cambio):
    assert registrar_movimiento(cliente, ana, categoria_id=comida, **cambio).status_code == 422


@pytest.mark.parametrize("metodo", ["get", "post"])
def test_sin_token_da_401(cliente, metodo):
    cuerpo = {"categoria_id": 1, "tipo": "gasto", "monto": "1", "fecha": "2026-12-06"} if metodo == "post" else None
    assert cliente.request(metodo, "/movimientos", json=cuerpo).status_code == 401


# --- Presupuesto ---------------------------------------------------------------------


def test_gasto_sin_presupuesto_se_acepta(cliente, ana, comida):
    assert registrar_movimiento(cliente, ana, categoria_id=comida, monto="99999").status_code == 201


def test_gasto_que_deja_el_consumo_justo_en_el_limite_se_acepta(cliente, ana, comida):
    crear_presupuesto(cliente, ana, comida, "2026-12", "100")
    assert registrar_movimiento(cliente, ana, categoria_id=comida, monto="60").status_code == 201
    assert registrar_movimiento(cliente, ana, categoria_id=comida, monto="40").status_code == 201


def test_gasto_que_supera_el_limite_da_409_y_no_se_guarda(cliente, ana, comida):
    crear_presupuesto(cliente, ana, comida, "2026-12", "100")
    registrar_movimiento(cliente, ana, categoria_id=comida, monto="60")
    respuesta = registrar_movimiento(cliente, ana, categoria_id=comida, monto="40.01")
    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == "El gasto supera el presupuesto de 2026-12: quedan 40.00 disponibles."
    assert len(cliente.get("/movimientos", headers=ana).json()) == 1


def test_el_presupuesto_solo_aplica_a_su_mes(cliente, ana, comida):
    crear_presupuesto(cliente, ana, comida, "2026-12", "10")
    assert registrar_movimiento(cliente, ana, categoria_id=comida, monto="50", fecha="2026-11-30").status_code == 201
    assert registrar_movimiento(cliente, ana, categoria_id=comida, monto="50", fecha="2027-01-01").status_code == 201
    assert registrar_movimiento(cliente, ana, categoria_id=comida, monto="50", fecha="2026-12-31").status_code == 409


def test_los_gastos_anulados_no_cuentan_para_el_limite(cliente, ana, comida, sql):
    crear_presupuesto(cliente, ana, comida, "2026-12", "100")
    registrar_movimiento(cliente, ana, categoria_id=comida, monto="100")
    sql("UPDATE movimiento SET estado = 'anulado'")
    assert registrar_movimiento(cliente, ana, categoria_id=comida, monto="100").status_code == 201


def test_los_ingresos_no_se_limitan(cliente, ana, sueldo):
    assert registrar_movimiento(cliente, ana, categoria_id=sueldo, tipo="ingreso", monto="1000000").status_code == 201


# --- Aislamiento entre usuarios ------------------------------------------------------


def test_un_usuario_no_ve_los_movimientos_de_otro(cliente, ana, beto, comida):
    registrar_movimiento(cliente, ana, categoria_id=comida)
    assert cliente.get("/movimientos", headers=beto).json() == []


def test_no_se_puede_registrar_en_la_categoria_de_otro(cliente, ana, beto, comida, sql):
    respuesta = registrar_movimiento(cliente, beto, categoria_id=comida)
    assert respuesta.status_code == 404  # no revela que la categoría existe
    assert sql("SELECT count(*) FROM movimiento") == [(0,)]


def test_los_gastos_de_otro_usuario_no_consumen_mi_presupuesto(cliente, ana, beto, comida):
    crear_presupuesto(cliente, ana, comida, "2026-12", "100")
    comida_de_beto = crear_categoria(cliente, beto, "Comida")
    registrar_movimiento(cliente, beto, categoria_id=comida_de_beto, monto="500")
    assert registrar_movimiento(cliente, ana, categoria_id=comida, monto="100").status_code == 201


def test_no_se_puede_registrar_a_nombre_de_otro(cliente, ana, beto, comida, sql):
    [(beto_id,)] = sql("SELECT id FROM usuario WHERE nombre_usuario = 'beto'")
    assert registrar_movimiento(cliente, ana, categoria_id=comida, usuario_id=beto_id).status_code == 422
