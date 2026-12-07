"""Pantalla de Presupuesto-DMC (Streamlit).

Consume la API por HTTP con `ui/cliente_api.py`; nunca toca la base directamente. El token de la sesión
se guarda solo en `st.session_state` (ADR-0001), nunca en disco ni en logs.

Diseño (UI UX Pro Max, perfil "Personal Finance Tracker"): estilo minimalista suizo y accesible, tema
claro/oscuro en `.streamlit/config.toml`, iconos Material (sin emojis), cifras tabulares, el estado nunca
se comunica solo con color (siempre icono + texto), estados vacíos con la acción siguiente y una sola
acción principal por formulario.

Ejecutar (con la API levantada): `poetry run streamlit run ui/streamlit_app.py`
"""

from __future__ import annotations

import re
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))  # `streamlit run ui/...` solo agrega ui/ al path; hace falta la raíz

import altair as alt
import streamlit as st

from ui import cliente_api
from ui.cliente_api import ClienteAPI, ErrorAPI

NOMBRES_MES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]  # fmt: skip

PESTANAS_ACCESO = [":material/login: Iniciar sesión", ":material/person_add: Crear cuenta"]
PESTANAS_PRINCIPALES = [
    ":material/dashboard: Resumen",
    ":material/receipt_long: Movimientos",
    ":material/category: Categorías",
    ":material/savings: Presupuestos",
]

# Estado del consumo: siempre icono + texto, además del color (regla color-not-only).
ESTADO_CONSUMO = {
    "dentro_del_limite": ("Dentro del límite", ":green-badge[:material/check_circle: Dentro del límite]"),
    "excedido": ("Excedido", ":red-badge[:material/error: Excedido]"),
    None: ("Sin presupuesto", ":gray-badge[:material/remove: Sin presupuesto]"),
}
COLORES_CONSUMO = {"Dentro del límite": "#059669", "Excedido": "#DC2626", "Sin presupuesto": "#64748B"}

ESTILOS = """
<style>
/* Cifras tabulares: los montos no "bailan" y se comparan columna con columna (regla number-tabular). */
[data-testid="stMetricValue"], [data-testid="stDataFrame"], [data-testid="stProgress"] {
  font-variant-numeric: tabular-nums;
}
[data-testid="stMetricLabel"] p { font-weight: 500; letter-spacing: 0.01em; }
/* Respeta a quien pide menos movimiento en su sistema (regla reduced-motion). */
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation-duration: 0.01ms !important; transition-duration: 0.01ms !important; }
}
</style>
"""


# --- Utilidades ----------------------------------------------------------------------


def meses_disponibles(hoy: date, atras: int = 24, adelante: int = 12) -> list[str]:
    """Meses 'YYYY-MM' desde `atras` meses antes de hoy hasta `adelante` meses después."""
    base = hoy.year * 12 + hoy.month - 1
    return [f"{n // 12:04d}-{n % 12 + 1:02d}" for n in range(base - atras, base + adelante + 1)]


def etiqueta_mes(mes: str) -> str:
    anio, numero = mes.split("-")
    return f"{NOMBRES_MES[int(numero) - 1].capitalize()} {anio}"


def fecha_por_defecto(mes: str, hoy: date) -> date:
    """Hoy si el mes elegido es el actual; si no, el primer día del mes elegido."""
    if hoy.strftime("%Y-%m") == mes:
        return hoy
    anio, numero = map(int, mes.split("-"))
    return date(anio, numero, 1)


def dinero(valor: str | Decimal | None) -> str:
    """'1234.5' → '1,234.50'. La API envía los montos como texto para no perder precisión."""
    return "—" if valor is None else f"{Decimal(str(valor)):,.2f}"


def con_signo(valor: str | Decimal, tipo: str) -> str:
    """'+1,234.50' para ingresos y '−1,234.50' para gastos (signo además del color)."""
    return f"{'+' if tipo == 'ingreso' else '−'}{dinero(valor)}"


def texto_plano(texto: str) -> str:
    """Escapa el Markdown de Streamlit en textos del usuario (nombres de categorías)."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|~:<>$])", r"\\\1", texto)


def cliente() -> ClienteAPI:
    return ClienteAPI(cliente_api.obtener_http(), st.session_state.get("token"))


def llamar(funcion, *args, **opciones):
    """Llama a la API y muestra el error si falla (devuelve None). Si el token ya no sirve, vuelve al acceso."""
    try:
        return funcion(*args, **opciones)
    except ErrorAPI as error:
        if error.estado == 401 and st.session_state.get("token"):
            for clave in ("token", "usuario"):
                st.session_state.pop(clave, None)
            st.session_state["aviso"] = ("warning", "Tu sesión venció o se cerró. Inicia sesión de nuevo.")
            st.rerun()
        st.error(error.detalle, icon=":material/error:")
        return None


def avisar(mensaje: str) -> None:
    """Guarda un mensaje de éxito para mostrarlo (como toast) después del st.rerun()."""
    st.session_state["aviso"] = ("success", mensaje)
    st.rerun()


def mostrar_aviso() -> None:
    aviso = st.session_state.pop("aviso", None)
    if not aviso:
        return
    tipo, mensaje = aviso
    if tipo == "success":
        st.toast(mensaje, icon=":material/check_circle:")  # se cierra solo: confirmación no crítica
    else:
        st.warning(mensaje, icon=":material/schedule:")  # persiste: el usuario debe actuar


# --- Acceso: iniciar sesión o crear cuenta -------------------------------------------


def entrar(api: ClienteAPI, nombre_usuario: str, contrasena: str) -> bool:
    token = llamar(api.iniciar_sesion, nombre_usuario, contrasena)
    if token:
        st.session_state["token"] = token
        st.session_state["usuario"] = nombre_usuario.strip()
    return bool(token)


def formulario_entrar(api: ClienteAPI) -> None:
    with st.form("form_entrar", border=False):
        nombre = st.text_input("Usuario", key="entrar_usuario", autocomplete="username")
        contrasena = st.text_input(
            "Contraseña", type="password", key="entrar_contrasena", autocomplete="current-password"
        )
        enviado = st.form_submit_button(
            "Iniciar sesión", key="boton_entrar", type="primary", icon=":material/login:", width="stretch"
        )
    if enviado:
        if not nombre.strip() or not contrasena:
            st.error("Escribe tu usuario y tu contraseña.", icon=":material/error:")
        else:
            with st.spinner("Verificando…"):
                ok = entrar(api, nombre, contrasena)
            if ok:
                st.rerun()


def formulario_registro(api: ClienteAPI) -> None:
    with st.form("form_registro", border=False):
        nombre = st.text_input(
            "Usuario", key="registro_usuario", autocomplete="username", help="Hasta 50 caracteres. No distingue mayúsculas."
        )
        contrasena = st.text_input(
            "Contraseña",
            type="password",
            key="registro_contrasena",
            autocomplete="new-password",
            help="Mínimo 8 caracteres. Puedes usar una frase con espacios.",
        )
        repetida = st.text_input(
            "Repite la contraseña", type="password", key="registro_repetida", autocomplete="new-password"
        )
        enviado = st.form_submit_button(
            "Crear cuenta", key="boton_registro", type="primary", icon=":material/person_add:", width="stretch"
        )
    if not enviado:
        return
    if not nombre.strip():
        st.error("Elige un nombre de usuario.", icon=":material/error:")
    elif len(contrasena) < 8:
        st.error("La contraseña debe tener al menos 8 caracteres.", icon=":material/error:")
    elif contrasena != repetida:
        st.error("Las contraseñas no coinciden.", icon=":material/error:")
    else:
        with st.spinner("Creando tu cuenta…"):
            creada = llamar(api.registrar, nombre, contrasena) and entrar(api, nombre, contrasena)
        if creada:
            avisar(f"Cuenta creada. ¡Bienvenido, {nombre.strip()}!")


def pantalla_acceso() -> None:
    _, centro, _ = st.columns([1, 1.3, 1])
    with centro:
        st.title("Presupuesto DMC", anchor=False)
        st.caption("Registra tus ingresos y gastos, fija límites por categoría y conoce tu saldo del mes.")
        mostrar_aviso()
        api = cliente()
        with st.container(border=True):
            pestana_entrar, pestana_registro = st.tabs(PESTANAS_ACCESO)
            with pestana_entrar:
                formulario_entrar(api)
            with pestana_registro:
                formulario_registro(api)
        st.caption(":material/lock: Tus datos son privados: cada cuenta ve solo su propia información.")


# --- Resumen -------------------------------------------------------------------------


ALTO_FILA_GRAFICO = 44  # px por categoría en el gráfico de gasto


def grafico_gastos(detalle: list[dict]) -> alt.LayerChart:
    """Gráfico de viñeta (bullet chart): por categoría, una barra clara con el límite del mes y,
    encima, una barra más delgada con lo gastado, del color de su estado.

    El alto va por fila (`Step`) y el ajuste solo es a lo ancho (`fit-x`). Con el `fit` que Streamlit pone
    por defecto, el alto fijo incluía leyenda y ejes, y con pocas categorías las barras quedaban en 0 px.
    """
    filas = [
        {
            "Categoría": fila["nombre"],
            "Gastado": float(Decimal(fila["gastado"])),
            "Límite": float(Decimal(fila["limite"])) if fila["limite"] else None,
            "Estado": ESTADO_CONSUMO[fila["consumo"]][0],
        }
        for fila in detalle
    ]
    filas.sort(key=lambda f: (-f["Gastado"], f["Categoría"]))  # de mayor a menor gasto
    presentes = [estado for estado in COLORES_CONSUMO if any(f["Estado"] == estado for f in filas)]
    ayuda = [
        alt.Tooltip("Categoría:N"),
        alt.Tooltip("Gastado:Q", format=",.2f"),
        alt.Tooltip("Límite:Q", format=",.2f"),
        alt.Tooltip("Estado:N"),
    ]
    base = alt.Chart(alt.Data(values=filas)).encode(
        y=alt.Y(
            "Categoría:N",
            sort=[f["Categoría"] for f in filas],  # orden explícito: las dos capas lo comparten
            title=None,
            axis=alt.Axis(labelLimit=160, labelFontSize=13, labelPadding=8, ticks=False, domain=False),
        ),
        tooltip=ayuda,
    )
    eje_x = alt.Axis(format=",.0f", tickCount=5, grid=True, gridOpacity=0.35, domain=False, ticks=False)
    limites = base.transform_filter("datum['Límite'] != null").mark_bar(
        color="#94A3B8", opacity=0.28, cornerRadius=4, height={"band": 0.78}
    ).encode(x=alt.X("Límite:Q", title=None, axis=eje_x))
    gastado = base.mark_bar(cornerRadius=4, height={"band": 0.42}).encode(
        x=alt.X("Gastado:Q", title=None, axis=eje_x),
        color=alt.Color(
            "Estado:N",
            # Solo los estados que hay este mes: una leyenda "Excedido" sin barras rojas confunde.
            scale=alt.Scale(domain=presentes, range=[COLORES_CONSUMO[e] for e in presentes]),
            legend=alt.Legend(orient="top", title=None, symbolType="square", labelFontSize=12),
        ),
    )
    return (
        alt.layer(limites, gastado)
        .properties(height=alt.Step(ALTO_FILA_GRAFICO), autosize=alt.AutoSizeParams(type="fit-x", contains="padding"))
        .configure_view(strokeWidth=0)
    )


def tarjeta_categoria(fila: dict) -> None:
    """Gasto de una categoría frente a su límite: barra de progreso + cifras + estado con icono y texto."""
    gastado, limite = Decimal(fila["gastado"]), fila["limite"]
    with st.container(border=True):
        nombre, estado = st.columns([3, 2], vertical_alignment="center")
        nombre.markdown(f"**{texto_plano(fila['nombre'])}**")
        estado.markdown(ESTADO_CONSUMO[fila["consumo"]][1], text_alignment="right")
        if limite:
            porcentaje = gastado / Decimal(limite) * 100
            st.progress(
                min(float(porcentaje) / 100, 1.0),
                text=f"{dinero(gastado)} de {dinero(limite)} · {porcentaje:.0f}%",
            )
        else:
            st.caption(f"{dinero(gastado)} gastados · sin presupuesto este mes")


def seccion_resumen(resumen: dict | None) -> None:
    if resumen is None:
        return
    ingresos, gastos, saldo = (Decimal(resumen[c]) for c in ("ingresos", "gastos", "saldo"))
    col_ingresos, col_gastos, col_saldo = st.columns(3)
    col_ingresos.metric("Ingresos", dinero(ingresos), border=True, help="Ingresos registrados en el mes.")
    col_gastos.metric("Gastos", dinero(gastos), border=True, help="Gastos registrados en el mes (sin anulados).")
    if saldo < 0 and ingresos:
        # El signo "-" hace que Streamlit lo muestre en rojo y con flecha hacia abajo.
        delta, color = f"-{dinero(-saldo)} más de lo que ingresaste", "normal"
    elif ingresos:
        delta, color = f"{saldo / ingresos * 100:.0f}% de tus ingresos", "normal"
    elif saldo < 0:
        delta, color = "Sin ingresos este mes", "off"
    else:
        delta, color = None, "off"
    col_saldo.metric(
        "Saldo", dinero(saldo), delta=delta, delta_color=color, border=True, help="Ingresos menos gastos del mes."
    )

    st.subheader("Gasto por categoría", anchor=False)
    detalle = resumen["gastos_por_categoria"]
    if not detalle:
        st.info(
            "Aún no hay gastos ni presupuestos este mes. Registra un gasto en **Movimientos** "
            "o fija un límite en **Presupuestos**.",
            icon=":material/insights:",
        )
        return
    grafico, tarjetas = st.columns([3, 2], gap="large")
    with grafico:
        st.altair_chart(grafico_gastos(detalle), width="stretch")
        st.caption("La barra clara es el límite del mes; la de color, lo gastado.")
    with tarjetas:
        for fila in detalle:
            tarjeta_categoria(fila)


# --- Movimientos ---------------------------------------------------------------------


def formulario_movimiento(api: ClienteAPI, mes: str, activas: list[dict]) -> None:
    st.subheader("Nuevo movimiento", anchor=False)
    if not activas:
        st.info("Primero crea una categoría en la pestaña **Categorías**.", icon=":material/category:")
        return
    with st.form("form_movimiento", clear_on_submit=True, border=False):
        categoria = st.selectbox(
            "Categoría",
            activas,
            format_func=lambda c: f"{c['nombre']} · {c['tipo']}",
            key="movimiento_categoria",
            help="El tipo (ingreso o gasto) es el de la categoría.",
        )
        monto = st.number_input(
            "Monto", min_value=0.01, step=0.01, format="%.2f", value=None, placeholder="0.00", key="movimiento_monto"
        )
        fecha = st.date_input(
            "Fecha", value=fecha_por_defecto(mes, date.today()), format="YYYY-MM-DD", key="movimiento_fecha"
        )
        descripcion = st.text_input(
            "Descripción (opcional)", max_chars=200, placeholder="Ej.: almuerzo", key="movimiento_descripcion"
        )
        enviado = st.form_submit_button(
            "Registrar movimiento", key="boton_movimiento", type="primary", icon=":material/add:", width="stretch"
        )
    if not enviado:
        return
    if monto is None:
        st.error("Ingresa un monto mayor que 0.", icon=":material/error:")
        return
    with st.spinner("Guardando…"):
        # El tipo sale de la categoría elegida: así nunca se envía un tipo que no coincida.
        creado = llamar(
            api.registrar_movimiento, categoria["id"], categoria["tipo"], monto, fecha.isoformat(), descripcion
        )
    if creado:
        mensaje = f"{categoria['tipo'].capitalize()} de {dinero(creado['monto'])} registrado"
        if creado["fecha"][:7] != mes:  # se guardó, pero en otro mes: dile dónde encontrarlo
            mensaje += f" en {etiqueta_mes(creado['fecha'][:7]).lower()}. Elige ese mes para verlo"
        avisar(mensaje + ".")


def lista_movimientos(api: ClienteAPI, mes: str, categorias: list[dict]) -> None:
    st.subheader(f"Movimientos de {etiqueta_mes(mes).lower()}", anchor=False)
    movimientos = llamar(api.movimientos, mes)
    if movimientos is None:
        return
    if not movimientos:
        st.info("No hay movimientos este mes. Registra el primero con el formulario.", icon=":material/receipt_long:")
        return
    nombres = {c["id"]: c["nombre"] for c in categorias}
    registrados = [m for m in movimientos if m["estado"] == "registrado"]
    st.caption(
        f"{len(movimientos)} movimientos · "
        f"{sum(1 for m in registrados if m['tipo'] == 'ingreso')} ingresos · "
        f"{sum(1 for m in registrados if m['tipo'] == 'gasto')} gastos"
    )
    st.dataframe(
        [
            {
                "Fecha": m["fecha"],
                "Categoría": nombres.get(m["categoria_id"], "?"),
                "Tipo": "↑ Ingreso" if m["tipo"] == "ingreso" else "↓ Gasto",
                "Monto": con_signo(m["monto"], m["tipo"]),
                "Descripción": m["descripcion"] or "",
                "Estado": m["estado"].capitalize(),
            }
            for m in movimientos
        ],
        hide_index=True,
        width="stretch",
        column_config={"Monto": st.column_config.TextColumn("Monto", alignment="right")},
    )


def seccion_movimientos(api: ClienteAPI, mes: str, categorias: list[dict]) -> None:
    formulario, lista = st.columns([2, 3], gap="large")
    with formulario, st.container(border=True):
        formulario_movimiento(api, mes, [c for c in categorias if c["estado"] == "activa"])
    with lista:
        lista_movimientos(api, mes, categorias)


# --- Categorías ----------------------------------------------------------------------


def seccion_categorias(api: ClienteAPI, categorias: list[dict]) -> None:
    formulario, lista = st.columns([2, 3], gap="large")
    with formulario, st.container(border=True):
        st.subheader("Nueva categoría", anchor=False)
        with st.form("form_categoria", clear_on_submit=True, border=False):
            nombre = st.text_input("Nombre", max_chars=50, placeholder="Ej.: Comida", key="categoria_nombre")
            tipo = st.radio(
                "Tipo", ["gasto", "ingreso"], format_func=str.capitalize, horizontal=True, key="categoria_tipo"
            )
            enviado = st.form_submit_button(
                "Crear categoría", key="boton_categoria", type="primary", icon=":material/add:", width="stretch"
            )
        if enviado:
            if not nombre.strip():
                st.error("Escribe un nombre para la categoría.", icon=":material/error:")
            else:
                creada = llamar(api.crear_categoria, nombre, tipo)
                if creada:
                    avisar(f"Categoría «{creada['nombre']}» creada.")

    with lista:
        st.subheader("Tus categorías", anchor=False)
        if not categorias:
            st.info("Aún no tienes categorías. Crea una de gasto (Comida) y otra de ingreso (Sueldo).", icon=":material/category:")
            return
        st.caption(
            f"{sum(1 for c in categorias if c['tipo'] == 'gasto')} de gasto · "
            f"{sum(1 for c in categorias if c['tipo'] == 'ingreso')} de ingreso"
        )
        st.dataframe(
            [
                {"Nombre": c["nombre"], "Tipo": c["tipo"].capitalize(), "Estado": c["estado"].capitalize()}
                for c in categorias
            ],
            hide_index=True,
            width="stretch",
        )


# --- Presupuestos --------------------------------------------------------------------


def seccion_presupuestos(api: ClienteAPI, mes: str, categorias: list[dict], resumen: dict | None) -> None:
    formulario, lista = st.columns([2, 3], gap="large")
    de_gasto = [c for c in categorias if c["tipo"] == "gasto"]
    with formulario, st.container(border=True):
        st.subheader("Nuevo presupuesto", anchor=False)
        st.caption(f"Límite de gasto para {etiqueta_mes(mes).lower()}.")
        if not de_gasto:
            st.info("Los presupuestos son para categorías de gasto: crea una primero.", icon=":material/category:")
        else:
            with st.form("form_presupuesto", clear_on_submit=True, border=False):
                categoria = st.selectbox(
                    "Categoría de gasto", de_gasto, format_func=lambda c: c["nombre"], key="presupuesto_categoria"
                )
                limite = st.number_input(
                    "Límite del mes",
                    min_value=0.01,
                    step=10.0,
                    format="%.2f",
                    value=None,
                    placeholder="0.00",
                    key="presupuesto_limite",
                    help="Un gasto que supere este límite se rechaza.",
                )
                enviado = st.form_submit_button(
                    "Guardar presupuesto", key="boton_presupuesto", type="primary", icon=":material/savings:", width="stretch"
                )
            if enviado:
                if limite is None:
                    st.error("Ingresa un límite mayor que 0.", icon=":material/error:")
                else:
                    creado = llamar(api.crear_presupuesto, categoria["id"], mes, limite)
                    if creado:
                        avisar(f"Presupuesto de {dinero(creado['limite'])} para «{categoria['nombre']}».")

    with lista:
        st.subheader(f"Presupuestos de {etiqueta_mes(mes).lower()}", anchor=False)
        presupuestos = llamar(api.presupuestos, mes)
        if presupuestos is None:
            return
        if not presupuestos:
            st.info("No hay presupuestos este mes. Fija un límite para controlar una categoría.", icon=":material/savings:")
            return
        nombres = {c["id"]: c["nombre"] for c in categorias}
        gastado = {f["categoria_id"]: Decimal(f["gastado"]) for f in (resumen or {}).get("gastos_por_categoria", [])}
        filas = []
        for p in presupuestos:
            limite_p, usado = Decimal(p["limite"]), gastado.get(p["categoria_id"], Decimal(0))
            filas.append(
                {
                    "Categoría": nombres.get(p["categoria_id"], "?"),
                    "Límite": dinero(limite_p),
                    "Gastado": dinero(usado),
                    "Disponible": dinero(max(limite_p - usado, Decimal(0))),
                    "Consumo": min(float(usado / limite_p * 100), 100.0),
                    "Estado": "Excedido" if usado > limite_p else "Dentro del límite",
                }
            )
        st.dataframe(
            filas,
            hide_index=True,
            width="stretch",
            column_config={
                "Límite": st.column_config.TextColumn("Límite", alignment="right"),
                "Gastado": st.column_config.TextColumn("Gastado", alignment="right"),
                "Disponible": st.column_config.TextColumn("Disponible", alignment="right"),
                "Consumo": st.column_config.ProgressColumn("Consumo", format="%.0f%%", min_value=0, max_value=100),
            },
        )


# --- Pantalla principal --------------------------------------------------------------


def al_cambiar_de_mes() -> None:
    """La fecha del formulario de movimientos vuelve a la del mes elegido.

    Streamlit conserva el valor de un widget con `key` aunque cambie su valor por defecto: sin esto,
    la fecha seguía en el mes anterior y el movimiento se guardaba donde no lo estabas viendo.
    """
    st.session_state.pop("movimiento_fecha", None)


def barra_lateral(api: ClienteAPI) -> str:
    hoy = date.today()
    meses = meses_disponibles(hoy)
    with st.sidebar:
        st.markdown("### :material/account_balance_wallet: Presupuesto DMC")
        st.caption(f":material/account_circle: Sesión de **{texto_plano(st.session_state['usuario'])}**")
        mes = st.selectbox(
            "Mes",
            meses,
            index=meses.index(hoy.strftime("%Y-%m")),
            format_func=etiqueta_mes,
            key="mes",
            on_change=al_cambiar_de_mes,
            help="Todo lo que ves corresponde a este mes.",
        )
        st.divider()
        # Acción de salida separada de la navegación (regla destructive-nav-separation).
        if st.button("Cerrar sesión", key="boton_salir", icon=":material/logout:", width="stretch"):
            llamar(api.cerrar_sesion)
            for clave in ("token", "usuario"):
                st.session_state.pop(clave, None)
            st.rerun()
    return mes


def pantalla_principal() -> None:
    api = cliente()
    mes = barra_lateral(api)
    st.title(etiqueta_mes(mes), anchor=False)
    st.caption("Tus ingresos, gastos y presupuestos del mes.")
    mostrar_aviso()
    categorias = llamar(api.categorias) or []
    resumen = llamar(api.resumen, mes)

    resumen_tab, movimientos_tab, categorias_tab, presupuestos_tab = st.tabs(PESTANAS_PRINCIPALES)
    with resumen_tab:
        seccion_resumen(resumen)
    with movimientos_tab:
        seccion_movimientos(api, mes, categorias)
    with categorias_tab:
        seccion_categorias(api, categorias)
    with presupuestos_tab:
        seccion_presupuestos(api, mes, categorias, resumen)


def main() -> None:
    st.set_page_config(
        page_title="Presupuesto DMC",
        page_icon=":material/account_balance_wallet:",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.html(ESTILOS)
    if st.session_state.get("token"):
        pantalla_principal()
    else:
        pantalla_acceso()


main()
