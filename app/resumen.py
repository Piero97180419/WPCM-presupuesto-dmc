"""Resumen del mes (solo lectura, sin tablas propias): saldo y gasto por categoría del usuario actual.

Se calcula con las funciones públicas de `movimientos`, `categorias` y `presupuestos`; no se guarda.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.categorias import listar_categorias
from app.db import lectura
from app.modelos import PATRON_MES, Error, GastoCategoria, Resumen, desde_centimos
from app.movimientos import gasto_por_categoria, totales_del_mes
from app.presupuestos import limite_de
from app.usuarios import Conexion, UsuarioDelToken

router = APIRouter(
    prefix="/resumen",
    tags=["resumen"],
    responses={401: {"model": Error, "description": "Sin token válido."}},
)


@router.get("", response_model=Resumen)
def resumen_del_mes(
    usuario: UsuarioDelToken,
    conn: Conexion,
    mes: Annotated[str, Query(pattern=PATRON_MES, description="Mes a resumir (YYYY-MM).")],
) -> Resumen:
    """Ingresos, gastos y saldo (ingresos − gastos) del mes, y el gasto de cada categoría de gasto que tuvo
    gastos o presupuesto ese mes. Solo cuentan los movimientos `registrado`.

    Todas las consultas filtran por el usuario del token: lo que registren otros usuarios nunca aparece aquí.
    Se hacen en una sola transacción de lectura, así los totales y el detalle salen del mismo momento aunque
    el mismo usuario registre un gasto en paralelo (otra pestaña, un agente con su token).
    """
    with lectura(conn):
        ingresos, gastos = totales_del_mes(conn, usuario.id, mes)
        gastado_por_categoria = gasto_por_categoria(conn, usuario.id, mes)

        detalle = []
        for categoria in listar_categorias(conn, usuario.id, tipo="gasto"):
            gastado = gastado_por_categoria.get(categoria.id, 0)
            limite = limite_de(conn, usuario.id, categoria.id, mes)
            if gastado == 0 and limite is None:
                continue
            detalle.append(
                GastoCategoria(
                    categoria_id=categoria.id,
                    nombre=categoria.nombre,
                    gastado=desde_centimos(gastado),
                    limite=None if limite is None else desde_centimos(limite),
                    consumo=None if limite is None else ("excedido" if gastado > limite else "dentro_del_limite"),
                )
            )

    return Resumen(
        mes=mes,
        ingresos=desde_centimos(ingresos),
        gastos=desde_centimos(gastos),
        saldo=desde_centimos(ingresos - gastos),
        gastos_por_categoria=detalle,
    )
