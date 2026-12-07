"""Pruebas de /resumen (app/resumen.py)."""

import pytest

from tests.conftest import crear_categoria, crear_presupuesto, registrar_movimiento

VACIO = {"mes": "2026-12", "ingresos": "0.00", "gastos": "0.00", "saldo": "0.00", "gastos_por_categoria": []}


def _resumen(cliente, cabeceras, mes="2026-12"):
    respuesta = cliente.get("/resumen", params={"mes": mes}, headers=cabeceras)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def test_mes_sin_movimientos(cliente, ana):
    assert _resumen(cliente, ana) == VACIO


def test_saldo_y_gasto_por_categoria(cliente, ana):
    sueldo = crear_categoria(cliente, ana, "Sueldo", "ingreso")
    comida = crear_categoria(cliente, ana, "Comida")
    transporte = crear_categoria(cliente, ana, "Transporte")
    crear_categoria(cliente, ana, "Ocio")  # sin gastos ni presupuesto: no aparece
    crear_presupuesto(cliente, ana, comida, "2026-12", "500")
    registrar_movimiento(cliente, ana, categoria_id=sueldo, tipo="ingreso", monto="3000")
    registrar_movimiento(cliente, ana, categoria_id=comida, monto="120.50")
    registrar_movimiento(cliente, ana, categoria_id=transporte, monto="30")

    assert _resumen(cliente, ana) == {
        "mes": "2026-12",
        "ingresos": "3000.00",
        "gastos": "150.50",
        "saldo": "2849.50",
        "gastos_por_categoria": [
            {"categoria_id": comida, "nombre": "Comida", "gastado": "120.50", "limite": "500.00", "consumo": "dentro_del_limite"},
            {"categoria_id": transporte, "nombre": "Transporte", "gastado": "30.00", "limite": None, "consumo": None},
        ],
    }


def test_saldo_negativo(cliente, ana):
    comida = crear_categoria(cliente, ana)
    registrar_movimiento(cliente, ana, categoria_id=comida, monto="20")
    assert _resumen(cliente, ana)["saldo"] == "-20.00"


def test_categoria_con_presupuesto_y_sin_gastos_aparece(cliente, ana):
    comida = crear_categoria(cliente, ana)
    crear_presupuesto(cliente, ana, comida, "2026-12", "100")
    [detalle] = _resumen(cliente, ana)["gastos_por_categoria"]
    assert detalle["gastado"] == "0.00"
    assert detalle["consumo"] == "dentro_del_limite"


def test_excedido_si_el_limite_baja_por_debajo_de_lo_gastado(cliente, ana, sql):
    comida = crear_categoria(cliente, ana)
    crear_presupuesto(cliente, ana, comida, "2026-12", "100")
    registrar_movimiento(cliente, ana, categoria_id=comida, monto="80")
    sql("UPDATE presupuesto SET limite = 5000")  # 50.00: aún no hay endpoint para editar el límite
    [detalle] = _resumen(cliente, ana)["gastos_por_categoria"]
    assert detalle["consumo"] == "excedido"


def test_no_cuenta_anulados_ni_otros_meses(cliente, ana, sql):
    sueldo = crear_categoria(cliente, ana, "Sueldo", "ingreso")
    comida = crear_categoria(cliente, ana)
    registrar_movimiento(cliente, ana, categoria_id=sueldo, tipo="ingreso", monto="100", fecha="2026-11-30")
    registrar_movimiento(cliente, ana, categoria_id=comida, monto="10", fecha="2027-01-01")
    anulado = registrar_movimiento(cliente, ana, categoria_id=comida, monto="99").json()["id"]
    sql("UPDATE movimiento SET estado = 'anulado' WHERE id = ?", (anulado,))
    assert _resumen(cliente, ana) == VACIO


@pytest.mark.parametrize("params", [{}, {"mes": "2026-13"}, {"mes": "diciembre"}])
def test_mes_faltante_o_invalido_da_422(cliente, ana, params):
    assert cliente.get("/resumen", params=params, headers=ana).status_code == 422


def test_sin_token_da_401(cliente):
    assert cliente.get("/resumen", params={"mes": "2026-12"}).status_code == 401


# --- Aislamiento entre usuarios ------------------------------------------------------


def test_el_resumen_solo_incluye_los_datos_del_usuario(cliente, ana, beto):
    sueldo = crear_categoria(cliente, ana, "Sueldo", "ingreso")
    comida = crear_categoria(cliente, ana)
    crear_presupuesto(cliente, ana, comida, "2026-12", "100")
    registrar_movimiento(cliente, ana, categoria_id=sueldo, tipo="ingreso", monto="1000")
    registrar_movimiento(cliente, ana, categoria_id=comida, monto="50")

    assert _resumen(cliente, beto) == VACIO
    assert _resumen(cliente, ana)["saldo"] == "950.00"


def test_el_resumen_sale_de_un_mismo_momento_aunque_el_usuario_registre_en_paralelo(
    cliente, ana, ruta_db, monkeypatch
):
    """Un gasto del mismo usuario (otra pestaña o un agente) que llega a mitad del cálculo no descuadra el
    resumen: totales y detalle salen del mismo estado de la base. El siguiente resumen ya lo incluye."""
    import sqlite3

    from app import resumen

    comida = crear_categoria(cliente, ana)
    registrar_movimiento(cliente, ana, categoria_id=comida, monto="10")
    original = resumen.totales_del_mes

    def totales_y_luego_llega_otro_gasto(conn, usuario_id, mes):
        totales = original(conn, usuario_id, mes)
        otra = sqlite3.connect(ruta_db)  # otra conexión escribe mientras se arma el resumen
        with otra:
            otra.execute(
                "INSERT INTO movimiento (usuario_id, categoria_id, tipo, monto, fecha) VALUES (?, ?, ?, ?, ?)",
                (usuario_id, comida, "gasto", 5000, "2026-12-07"),
            )
        otra.close()
        return totales

    monkeypatch.setattr(resumen, "totales_del_mes", totales_y_luego_llega_otro_gasto)
    datos = _resumen(cliente, ana)
    assert datos["gastos"] == "10.00"
    assert [d["gastado"] for d in datos["gastos_por_categoria"]] == ["10.00"]  # cuadra con el total

    monkeypatch.setattr(resumen, "totales_del_mes", original)
    siguiente = _resumen(cliente, ana)
    assert siguiente["gastos"] == "60.00"
    assert [d["gastado"] for d in siguiente["gastos_por_categoria"]] == ["60.00"]


def test_lo_que_registran_otros_usuarios_no_cambia_mi_resumen(cliente, ana, beto):
    comida_ana = crear_categoria(cliente, ana)
    registrar_movimiento(cliente, ana, categoria_id=comida_ana, monto="10")
    antes = _resumen(cliente, ana)
    comida_beto = crear_categoria(cliente, beto)
    sueldo_beto = crear_categoria(cliente, beto, "Sueldo", "ingreso")
    registrar_movimiento(cliente, beto, categoria_id=comida_beto, monto="999")
    registrar_movimiento(cliente, beto, categoria_id=sueldo_beto, tipo="ingreso", monto="5000")
    assert _resumen(cliente, ana) == antes
