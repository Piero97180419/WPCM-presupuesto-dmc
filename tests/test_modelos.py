"""Pruebas de los contratos de la API (app/modelos.py)."""

import json
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modelos import (
    Categoria,
    CategoriaNueva,
    Credenciales,
    GastoCategoria,
    Movimiento,
    MovimientoNuevo,
    Presupuesto,
    PresupuestoNuevo,
    Resumen,
    Sesion,
    Usuario,
    UsuarioNuevo,
    a_centimos,
    desde_centimos,
)

MOVIMIENTO = {"categoria_id": 1, "tipo": "gasto", "monto": "12.50", "fecha": "2026-12-06"}


# --- Montos ------------------------------------------------------------------------


@pytest.mark.parametrize("monto", ["12.50", "12.5", 12.5, 12, "0.01", "999999999.99"])
def test_monto_valido(monto):
    MovimientoNuevo(**MOVIMIENTO | {"monto": monto})


@pytest.mark.parametrize("monto", [0, -1, "0.00", "12.345", 0.001, "1000000000.00", "abc", None])
def test_monto_invalido(monto):
    with pytest.raises(ValidationError):
        MovimientoNuevo(**MOVIMIENTO | {"monto": monto})


@pytest.mark.parametrize(
    ("monto", "centimos"),
    [(Decimal("12.50"), 1250), (Decimal("0.01"), 1), (Decimal("0.1"), 10), (Decimal(7), 700)],
)
def test_conversion_a_centimos_y_de_vuelta(monto, centimos):
    assert a_centimos(monto) == centimos
    assert desde_centimos(centimos) == monto
    assert str(desde_centimos(centimos)).count(".") == 1
    assert len(str(desde_centimos(centimos)).split(".")[1]) == 2


def test_a_centimos_no_redondea():
    with pytest.raises(ValueError, match="más de 2 decimales"):
        a_centimos(Decimal("1.005"))


def test_float_0_1_no_pierde_precision():
    """0.1 en JSON llega como float; debe guardarse como 10 céntimos exactos."""
    modelo = MovimientoNuevo.model_validate_json(json.dumps(MOVIMIENTO | {"monto": 0.1}))
    assert a_centimos(modelo.monto) == 10


def test_los_montos_salen_como_texto_con_2_decimales():
    resumen = Resumen(
        mes="2026-12",
        ingresos=desde_centimos(300_000),
        gastos=desde_centimos(320_050),
        saldo=desde_centimos(-20_050),
        gastos_por_categoria=[],
    )
    datos = json.loads(resumen.model_dump_json())
    assert datos["ingresos"] == "3000.00"
    assert datos["saldo"] == "-200.50"


# --- Entradas: forma general -------------------------------------------------------


@pytest.mark.parametrize(
    ("modelo", "datos"),
    [
        (UsuarioNuevo, {"nombre_usuario": "ana", "contrasena": "una-clave-larga"}),
        (Credenciales, {"nombre_usuario": "ana", "contrasena": "x"}),
        (CategoriaNueva, {"nombre": "Comida", "tipo": "gasto"}),
        (PresupuestoNuevo, {"categoria_id": 1, "mes": "2026-12", "limite": "500"}),
        (MovimientoNuevo, MOVIMIENTO),
    ],
)
def test_entradas_rechazan_campos_desconocidos(modelo, datos):
    modelo(**datos)
    with pytest.raises(ValidationError, match="extra"):
        modelo(**datos, usuario_id=2)  # el usuario sale siempre del token, nunca del cuerpo


def test_entradas_recortan_espacios():
    assert CategoriaNueva(nombre="  Comida ", tipo="gasto").nombre == "Comida"


@pytest.mark.parametrize("nombre", ["", "   ", "x" * 51])
def test_nombre_de_categoria_invalido(nombre):
    with pytest.raises(ValidationError):
        CategoriaNueva(nombre=nombre, tipo="gasto")


@pytest.mark.parametrize("tipo", ["Gasto", "ahorro", ""])
def test_tipo_invalido(tipo):
    with pytest.raises(ValidationError):
        CategoriaNueva(nombre="Comida", tipo=tipo)


@pytest.mark.parametrize("categoria_id", [0, -1, "uno"])
def test_ids_deben_ser_enteros_positivos(categoria_id):
    with pytest.raises(ValidationError):
        MovimientoNuevo(**MOVIMIENTO | {"categoria_id": categoria_id})


# --- Usuarios y sesiones -----------------------------------------------------------


@pytest.mark.parametrize("contrasena", ["corta", "x" * 129])
def test_contrasena_de_registro_fuera_de_rango(contrasena):
    with pytest.raises(ValidationError):
        UsuarioNuevo(nombre_usuario="ana", contrasena=contrasena)


def test_la_contrasena_no_aparece_en_repr_ni_en_el_volcado():
    usuario = UsuarioNuevo(nombre_usuario="ana", contrasena="una-clave-larga")
    assert "una-clave-larga" not in repr(usuario)
    assert "una-clave-larga" not in usuario.model_dump_json()
    assert usuario.contrasena.get_secret_value() == "una-clave-larga"


def test_la_contrasena_conserva_sus_espacios():
    for modelo in (UsuarioNuevo, Credenciales):
        datos = modelo(nombre_usuario=" ana ", contrasena="  clave con espacios  ")
        assert datos.contrasena.get_secret_value() == "  clave con espacios  "
        assert datos.nombre_usuario == "ana"


def test_el_token_no_aparece_en_repr_pero_si_en_la_respuesta():
    sesion = Sesion(token="secreto-123", expira_en="2026-12-07T10:00:00Z")
    assert "secreto-123" not in repr(sesion)
    assert json.loads(sesion.model_dump_json())["token"] == "secreto-123"
    assert sesion.tipo == "bearer"


def test_nombre_de_usuario_vacio_es_invalido():
    with pytest.raises(ValidationError):
        Credenciales(nombre_usuario="  ", contrasena="x")


@pytest.mark.parametrize(
    ("modelo", "datos"),
    [
        (Usuario, {"id": 1, "nombre_usuario": "ana", "creado_en": "2026-12-06T10:00:00Z"}),
        (Categoria, {"id": 1, "nombre": "Comida", "tipo": "gasto", "estado": "activa"}),
        (Presupuesto, {"id": 1, "categoria_id": 1, "mes": "2026-12", "limite": "1.00", "estado": "abierto"}),
    ],
)
def test_las_salidas_no_exponen_hashes_ni_usuario_id(modelo, datos):
    campos = set(modelo.model_fields)
    assert not campos & {"usuario_id", "hash_contrasena", "token_hash", "contrasena"}
    modelo(**datos)


# --- Presupuestos ------------------------------------------------------------------


@pytest.mark.parametrize("mes", ["2026-12", "2027-01"])
def test_mes_valido(mes):
    PresupuestoNuevo(categoria_id=1, mes=mes, limite="10")


@pytest.mark.parametrize("mes", ["2026-13", "2026-00", "2026-1", "26-12", "2026-12-01", "diciembre"])
def test_mes_invalido(mes):
    with pytest.raises(ValidationError):
        PresupuestoNuevo(categoria_id=1, mes=mes, limite="10")


# --- Movimientos -------------------------------------------------------------------


def test_fecha_se_lee_como_date():
    assert MovimientoNuevo(**MOVIMIENTO).fecha == date(2026, 12, 6)


@pytest.mark.parametrize("fecha", ["2026-02-30", "2026-13-01", "06/12/2026", "abc"])
def test_fecha_invalida(fecha):
    with pytest.raises(ValidationError):
        MovimientoNuevo(**MOVIMIENTO | {"fecha": fecha})


@pytest.mark.parametrize(("descripcion", "esperada"), [(None, None), ("", None), ("   ", None), (" Almuerzo ", "Almuerzo")])
def test_descripcion_vacia_se_guarda_como_none(descripcion, esperada):
    assert MovimientoNuevo(**MOVIMIENTO | {"descripcion": descripcion}).descripcion == esperada


def test_descripcion_demasiado_larga():
    with pytest.raises(ValidationError):
        MovimientoNuevo(**MOVIMIENTO | {"descripcion": "x" * 201})


def test_movimiento_de_salida_acepta_una_fila_convertida():
    movimiento = Movimiento(
        id=1,
        categoria_id=2,
        tipo="gasto",
        monto=desde_centimos(1250),
        fecha="2026-12-06",
        descripcion=None,
        estado="anulado",
        creado_en="2026-12-06T10:00:00Z",
    )
    assert json.loads(movimiento.model_dump_json())["monto"] == "12.50"


# --- Resumen -----------------------------------------------------------------------


def test_gasto_sin_presupuesto_tiene_limite_y_consumo_nulos():
    gasto = GastoCategoria(categoria_id=2, nombre="Comida", gastado=desde_centimos(500), limite=None, consumo=None)
    assert gasto.limite is None
    assert gasto.consumo is None


def test_consumo_invalido():
    with pytest.raises(ValidationError):
        GastoCategoria(categoria_id=2, nombre="Comida", gastado="5.00", limite="1.00", consumo="pasado")
