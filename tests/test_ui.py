"""Pruebas de la pantalla Streamlit (ui/) contra la API real (TestClient con base en tmp_path).

- ClienteAPI: cada operación habla con la API por HTTP y traduce los errores.
- AppTest: ejecuta ui/streamlit_app.py sin navegador, con el cliente HTTP apuntando al TestClient.
"""

import ast
import json
import re
from datetime import date
from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import CONTRASENA
from ui import cliente_api
from ui.cliente_api import ClienteAPI, ErrorAPI

UI = Path(__file__).resolve().parents[1] / "ui"
APP = UI / "streamlit_app.py"
MES_ACTUAL = date.today().strftime("%Y-%m")


# --- La pantalla no toca la base -------------------------------------------------------


@pytest.mark.parametrize("archivo", sorted(UI.glob("*.py")), ids=lambda p: p.name)
def test_la_ui_no_importa_sqlite_ni_el_acceso_a_datos(archivo):
    """Regla de AGENTS.md: la pantalla solo usa la API."""
    arbol = ast.parse(archivo.read_text(encoding="utf-8"))
    modulos = {alias.name for nodo in ast.walk(arbol) if isinstance(nodo, ast.Import) for alias in nodo.names}
    modulos |= {nodo.module or "" for nodo in ast.walk(arbol) if isinstance(nodo, ast.ImportFrom)}
    assert not {m for m in modulos if m.split(".")[0] in {"sqlite3", "app"}}


# --- ClienteAPI ------------------------------------------------------------------------


@pytest.fixture
def api(cliente):
    return ClienteAPI(cliente)


def test_flujo_completo_por_http(api):
    api.registrar("ana", CONTRASENA)
    assert api.iniciar_sesion("ana", CONTRASENA) == api.token
    sueldo = api.crear_categoria("Sueldo", "ingreso")
    comida = api.crear_categoria("Comida", "gasto")
    api.crear_presupuesto(comida["id"], "2026-12", 500)
    api.registrar_movimiento(sueldo["id"], "ingreso", 3000, "2026-12-01")
    gasto = api.registrar_movimiento(comida["id"], "gasto", 0.1, "2026-12-02", "")
    assert gasto["monto"] == "0.10"  # el float 0.1 viaja como "0.10", sin perder precisión
    assert gasto["descripcion"] is None

    assert [c["nombre"] for c in api.categorias(tipo="gasto")] == ["Comida"]
    assert [p["limite"] for p in api.presupuestos("2026-12")] == ["500.00"]
    assert len(api.movimientos("2026-12")) == 2
    assert api.resumen("2026-12")["saldo"] == "2999.90"

    api.cerrar_sesion()
    assert api.token is None


def test_los_errores_de_la_api_llegan_con_su_codigo_y_mensaje(api):
    api.registrar("ana", CONTRASENA)
    with pytest.raises(ErrorAPI) as error:
        api.registrar("ANA", CONTRASENA)
    assert error.value.estado == 409
    assert error.value.detalle == "El nombre de usuario ya existe."


def test_errores_de_validacion_se_resumen_por_campo(api):
    with pytest.raises(ErrorAPI) as error:
        api.registrar("ana", "corta")
    assert error.value.estado == 422
    assert error.value.detalle.startswith("contrasena:")


def test_sin_token_da_error_401(api):
    with pytest.raises(ErrorAPI) as error:
        api.categorias()
    assert error.value.estado == 401


def test_sin_conexion_da_un_mensaje_con_el_comando_para_levantar_la_api():
    http = httpx.Client(base_url="http://127.0.0.1:9", timeout=1)  # puerto sin servidor
    with pytest.raises(ErrorAPI) as error:
        ClienteAPI(http).categorias()
    assert error.value.estado == 0
    assert cliente_api.COMANDO_API in error.value.detalle


def test_la_url_de_la_api_sale_de_la_variable_de_entorno(monkeypatch):
    cliente_api.obtener_http.cache_clear()
    monkeypatch.setenv("PRESUPUESTO_API_URL", "http://api.ejemplo:9000")
    try:
        assert str(cliente_api.obtener_http().base_url) == "http://api.ejemplo:9000"
    finally:
        cliente_api.obtener_http.cache_clear()


# --- Pantalla (AppTest) ------------------------------------------------------------------


@pytest.fixture
def pantalla(cliente, monkeypatch):
    """La app Streamlit con su cliente HTTP apuntando a la API de prueba."""
    monkeypatch.setattr(cliente_api, "obtener_http", lambda: cliente)
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


def _textos(at) -> str:
    """Todo el texto visible: títulos, mensajes (incluidos los toasts), métricas y tablas."""
    grupos = (at.title, at.subheader, at.caption, at.markdown, at.success, at.error, at.info, at.warning, at.toast)
    partes = [e.value for grupo in grupos for e in grupo]
    partes += [f"{m.label} {m.value}" for m in at.metric]
    partes += [e.proto.text for e in at.get("progress")]  # texto de las barras de progreso
    partes += [df.value.to_string() for df in at.dataframe]
    return "\n".join(str(p) for p in partes)


def _pestanas(at) -> list[str]:
    """Etiquetas de las pestañas sin el icono Material (`:material/login: Iniciar sesión` → `Iniciar sesión`)."""
    return [re.sub(r"^:material/[a-z_]+: ", "", t.label) for t in at.tabs]


def _entrar(at, usuario="ana"):
    at.text_input(key="entrar_usuario").input(usuario)
    at.text_input(key="entrar_contrasena").input(CONTRASENA)
    at.button(key="boton_entrar").click().run()
    assert not at.exception, at.exception


def _crear_cuenta(at, usuario="ana", repetida=CONTRASENA):
    at.text_input(key="registro_usuario").input(usuario)
    at.text_input(key="registro_contrasena").input(CONTRASENA)
    at.text_input(key="registro_repetida").input(repetida)
    at.button(key="boton_registro").click().run()
    assert not at.exception, at.exception


def test_sin_sesion_muestra_el_acceso(pantalla):
    assert pantalla.title[0].value == "Presupuesto DMC"
    assert _pestanas(pantalla) == ["Iniciar sesión", "Crear cuenta"]
    assert "token" not in pantalla.session_state


def test_crear_cuenta_entra_y_muestra_el_resumen_vacio(pantalla):
    _crear_cuenta(pantalla)
    assert pantalla.session_state["usuario"] == "ana"
    assert _pestanas(pantalla) == ["Resumen", "Movimientos", "Categorías", "Presupuestos"]
    texto = _textos(pantalla)
    assert "Cuenta creada" in texto
    assert "Saldo 0.00" in texto
    assert "Aún no hay gastos ni presupuestos este mes." in texto


def test_contrasenas_distintas_no_crean_la_cuenta(pantalla, cliente):
    _crear_cuenta(pantalla, repetida="otra-clave-larga")
    assert "Las contraseñas no coinciden." in _textos(pantalla)
    assert cliente.post("/sesiones", json={"nombre_usuario": "ana", "contrasena": CONTRASENA}).status_code == 401


def test_credenciales_incorrectas_muestran_el_error_de_la_api(pantalla):
    _entrar(pantalla, "nadie")
    assert "Usuario o contraseña incorrectos." in _textos(pantalla)
    assert "token" not in pantalla.session_state


def test_flujo_categoria_presupuesto_y_gasto(pantalla):
    _crear_cuenta(pantalla)

    pantalla.text_input(key="categoria_nombre").input("Comida")
    pantalla.radio(key="categoria_tipo").set_value("gasto")
    pantalla.button(key="boton_categoria").click().run()
    assert "Categoría «Comida» creada." in _textos(pantalla)

    pantalla.number_input(key="presupuesto_limite").set_value(100.0)
    pantalla.button(key="boton_presupuesto").click().run()
    assert "Presupuesto de 100.00 para «Comida»." in _textos(pantalla)

    pantalla.number_input(key="movimiento_monto").set_value(30.5)
    pantalla.text_input(key="movimiento_descripcion").input("Mercado")
    pantalla.button(key="boton_movimiento").click().run()
    texto = _textos(pantalla)
    assert "Gasto de 30.50 registrado." in texto
    assert "Gastos 30.50" in texto
    assert "Saldo -30.50" in texto
    assert "Mercado" in texto

    # Un gasto que supera el presupuesto: la pantalla muestra el 409 de la API.
    pantalla.number_input(key="movimiento_monto").set_value(80.0)
    pantalla.button(key="boton_movimiento").click().run()
    assert re.search(r"supera el presupuesto de \d{4}-\d{2}: quedan 69.50", _textos(pantalla))


def test_cerrar_sesion_vuelve_al_acceso_y_revoca_el_token(pantalla, cliente):
    _crear_cuenta(pantalla)
    token = pantalla.session_state["token"]
    pantalla.button(key="boton_salir").click().run()
    assert "token" not in pantalla.session_state
    assert _pestanas(pantalla) == ["Iniciar sesión", "Crear cuenta"]
    assert cliente.get("/categorias", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_sesion_vencida_vuelve_al_acceso_con_aviso(pantalla, sql):
    _crear_cuenta(pantalla)
    sql("DELETE FROM sesion")
    pantalla.run()
    assert "token" not in pantalla.session_state
    assert "Tu sesión venció o se cerró" in _textos(pantalla)


def test_cada_usuario_ve_solo_sus_datos_en_la_pantalla(pantalla, cliente, monkeypatch):
    _crear_cuenta(pantalla, "ana")
    pantalla.text_input(key="categoria_nombre").input("Secreta de Ana")
    pantalla.button(key="boton_categoria").click().run()

    otra = AppTest.from_file(str(APP), default_timeout=30)
    otra.run()
    _crear_cuenta(otra, "beto")
    assert "Secreta de Ana" not in _textos(otra)
    assert "Aún no tienes categorías." in _textos(otra)


def test_el_selector_de_mes_empieza_en_el_mes_actual(pantalla):
    _crear_cuenta(pantalla)
    assert pantalla.selectbox(key="mes").value == MES_ACTUAL


# --- Diseño y validaciones de los formularios ------------------------------------------


def test_las_pestanas_usan_iconos_material_y_no_emojis(pantalla):
    _crear_cuenta(pantalla)
    assert all(t.label.startswith(":material/") for t in pantalla.tabs)
    assert not re.search(r"[🌀-🫿]", APP.read_text(encoding="utf-8"))  # regla no-emoji-icons


def test_validaciones_en_el_formulario_sin_llamar_a_la_api(pantalla, cliente):
    pantalla.button(key="boton_entrar").click().run()
    assert "Escribe tu usuario y tu contraseña." in _textos(pantalla)

    pantalla.text_input(key="registro_usuario").input("ana")
    pantalla.text_input(key="registro_contrasena").input("corta")
    pantalla.text_input(key="registro_repetida").input("corta")
    pantalla.button(key="boton_registro").click().run()
    assert "La contraseña debe tener al menos 8 caracteres." in _textos(pantalla)
    assert cliente.post("/sesiones", json={"nombre_usuario": "ana", "contrasena": "corta"}).status_code == 401


def test_monto_vacio_muestra_el_error_junto_al_formulario(pantalla):
    _crear_cuenta(pantalla)
    pantalla.text_input(key="categoria_nombre").input("Comida")
    pantalla.button(key="boton_categoria").click().run()
    pantalla.button(key="boton_movimiento").click().run()
    assert "Ingresa un monto mayor que 0." in _textos(pantalla)


def test_resumen_muestra_grafico_tarjetas_y_porcentaje_de_ahorro(pantalla):
    _crear_cuenta(pantalla)
    for nombre, tipo in (("Sueldo", "ingreso"), ("Comida", "gasto")):
        pantalla.text_input(key="categoria_nombre").input(nombre)
        pantalla.radio(key="categoria_tipo").set_value(tipo)
        pantalla.button(key="boton_categoria").click().run()
    # Comida es la única categoría de gasto: ya está elegida en el formulario de presupuesto.
    pantalla.number_input(key="presupuesto_limite").set_value(200.0)
    pantalla.button(key="boton_presupuesto").click().run()

    sueldo = next(i for i, o in enumerate(pantalla.selectbox(key="movimiento_categoria").options) if "Sueldo" in o)
    pantalla.selectbox(key="movimiento_categoria").set_value(pantalla.selectbox(key="movimiento_categoria").options[sueldo])
    pantalla.number_input(key="movimiento_monto").set_value(1000.0)
    pantalla.button(key="boton_movimiento").click().run()
    pantalla.number_input(key="movimiento_monto").set_value(150.0)
    pantalla.button(key="boton_movimiento").click().run()
    assert not pantalla.exception, pantalla.exception

    texto = _textos(pantalla)
    assert "Saldo 850.00" in texto
    saldo = next(m for m in pantalla.metric if m.label == "Saldo")
    assert saldo.delta == "85% de tus ingresos"
    assert "150.00 de 200.00 · 75%" in texto  # barra de progreso de la tarjeta
    assert "Dentro del límite" in texto  # estado con texto, no solo color
    assert pantalla.get("vega_lite_chart")  # gráfico de gasto por categoría (Altair)


def test_al_cambiar_de_mes_el_movimiento_se_registra_en_el_mes_elegido(pantalla):
    """Al entrar, la fecha del formulario es la de hoy. Si cambias de mes, debe pasar al mes elegido:
    si se quedara en hoy, el movimiento se guardaría en otro mes y no aparecería en la lista."""
    _crear_cuenta(pantalla)
    pantalla.text_input(key="categoria_nombre").input("Sueldo")
    pantalla.radio(key="categoria_tipo").set_value("ingreso")
    pantalla.button(key="boton_categoria").click().run()

    otro_mes = "2026-01" if MES_ACTUAL != "2026-01" else "2025-12"
    pantalla.selectbox(key="mes").set_value(otro_mes).run()
    assert pantalla.date_input(key="movimiento_fecha").value.strftime("%Y-%m") == otro_mes

    pantalla.number_input(key="movimiento_monto").set_value(5000.0)
    pantalla.text_input(key="movimiento_descripcion").input("Sueldo de enero")
    pantalla.button(key="boton_movimiento").click().run()
    assert not pantalla.exception, pantalla.exception
    texto = _textos(pantalla)
    assert "Sueldo de enero" in texto  # aparece en la tabla del mes que estás viendo
    assert "Ingresos 5,000.00" in texto


def test_si_la_fecha_es_de_otro_mes_el_aviso_dice_donde_quedo(pantalla):
    _crear_cuenta(pantalla)
    pantalla.text_input(key="categoria_nombre").input("Sueldo")
    pantalla.radio(key="categoria_tipo").set_value("ingreso")
    pantalla.button(key="boton_categoria").click().run()

    pantalla.date_input(key="movimiento_fecha").set_value(date(2025, 3, 15))
    pantalla.number_input(key="movimiento_monto").set_value(100.0)
    pantalla.button(key="boton_movimiento").click().run()
    assert "Ingreso de 100.00 registrado en marzo 2025. Elige ese mes para verlo." in _textos(pantalla)


def test_el_grafico_fija_el_alto_por_fila_y_solo_ajusta_el_ancho(pantalla):
    """Con el `fit` por defecto de Streamlit el alto incluía leyenda y ejes: con 2 categorías las barras
    quedaban en 0 px. El gráfico debe traer su propio autosize (fit-x) y un alto por fila."""
    _crear_cuenta(pantalla)
    pantalla.text_input(key="categoria_nombre").input("Comida")
    pantalla.button(key="boton_categoria").click().run()
    pantalla.number_input(key="movimiento_monto").set_value(80.0)
    pantalla.button(key="boton_movimiento").click().run()

    spec = json.loads(pantalla.get("vega_lite_chart")[0].proto.spec)
    assert spec["autosize"]["type"] == "fit-x"
    assert "step" in spec["height"]
    assert "La barra clara es el límite del mes" in _textos(pantalla)


def test_saldo_negativo_dice_cuanto_te_pasaste_y_la_leyenda_solo_muestra_estados_presentes(pantalla):
    _crear_cuenta(pantalla)
    for nombre, tipo in (("Sueldo", "ingreso"), ("Comida", "gasto")):
        pantalla.text_input(key="categoria_nombre").input(nombre)
        pantalla.radio(key="categoria_tipo").set_value(tipo)
        pantalla.button(key="boton_categoria").click().run()
    caja = pantalla.selectbox(key="movimiento_categoria")
    caja.set_value(next(o for o in caja.options if "Sueldo" in o))
    pantalla.number_input(key="movimiento_monto").set_value(500.0)
    pantalla.button(key="boton_movimiento").click().run()
    caja = pantalla.selectbox(key="movimiento_categoria")
    caja.set_value(next(o for o in caja.options if "Comida" in o))
    pantalla.number_input(key="movimiento_monto").set_value(800.0)
    pantalla.button(key="boton_movimiento").click().run()
    assert not pantalla.exception, pantalla.exception

    saldo = next(m for m in pantalla.metric if m.label == "Saldo")
    assert saldo.value == "-300.00"
    assert saldo.delta == "-300.00 más de lo que ingresaste"
    spec = json.loads(pantalla.get("vega_lite_chart")[0].proto.spec)
    colores = next(capa["encoding"]["color"] for capa in spec["layer"] if "color" in capa.get("encoding", {}))
    assert colores["scale"]["domain"] == ["Sin presupuesto"]  # sin "Excedido" ni "Dentro del límite"
