"""Contexto presupuestos (dueño de la tabla `presupuesto`): límite mensual de gasto por categoría.

Interfaz pública para otros módulos (ADR-0002): `limite_de`. Lee categorías solo con la interfaz pública
de `categorias`, nunca con SQL sobre la tabla `categoria`.
"""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.categorias import obtener_categoria
from app.db import transaccion
from app.modelos import (
    PATRON_MES,
    Error,
    Presupuesto,
    PresupuestoNuevo,
    a_centimos,
    desde_centimos,
)
from app.usuarios import Conexion, UsuarioDelToken

router = APIRouter(
    prefix="/presupuestos",
    tags=["presupuestos"],
    responses={401: {"model": Error, "description": "Sin token válido."}},
)


def _presupuesto(fila: sqlite3.Row) -> Presupuesto:
    return Presupuesto(**(dict(fila) | {"limite": desde_centimos(fila["limite"])}))


def limite_de(conn: sqlite3.Connection, usuario_id: int, categoria_id: int, mes: str) -> int | None:
    """Límite en céntimos del presupuesto del usuario para esa categoría y mes, o None si no tiene."""
    fila = conn.execute(
        "SELECT limite FROM presupuesto WHERE usuario_id = ? AND categoria_id = ? AND mes = ?",
        (usuario_id, categoria_id, mes),
    ).fetchone()
    return fila["limite"] if fila else None


@router.get("", response_model=list[Presupuesto])
def listar(
    usuario: UsuarioDelToken,
    conn: Conexion,
    mes: Annotated[str | None, Query(pattern=PATRON_MES, description="Filtra por mes (YYYY-MM).")] = None,
) -> list[Presupuesto]:
    """Presupuestos del usuario actual, del más reciente al más antiguo."""
    filas = conn.execute(
        "SELECT id, categoria_id, mes, limite, estado FROM presupuesto"
        " WHERE usuario_id = ? AND (? IS NULL OR mes = ?) ORDER BY mes DESC, categoria_id",
        (usuario.id, mes, mes),
    ).fetchall()
    return [_presupuesto(fila) for fila in filas]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=Presupuesto,
    responses={
        404: {"model": Error, "description": "La categoría no existe."},
        409: {"model": Error, "description": "Ya hay un presupuesto para esa categoría y mes."},
        422: {"description": "Datos inválidos, o la categoría no es de gasto."},
    },
)
def crear(datos: PresupuestoNuevo, usuario: UsuarioDelToken, conn: Conexion) -> Presupuesto:
    """Fija el límite de gasto de una categoría de gasto en un mes. Queda `abierto`."""
    with transaccion(conn):
        categoria = obtener_categoria(conn, usuario.id, datos.categoria_id)
        if categoria is None:  # también si es de otro usuario: no se revela que existe
            raise HTTPException(status.HTTP_404_NOT_FOUND, "La categoría no existe.")
        if categoria.tipo != "gasto":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Solo las categorías de gasto tienen presupuesto.")
        if limite_de(conn, usuario.id, datos.categoria_id, datos.mes) is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Ya hay un presupuesto para esa categoría y mes.")
        fila = conn.execute(
            "INSERT INTO presupuesto (usuario_id, categoria_id, mes, limite) VALUES (?, ?, ?, ?)"
            " RETURNING id, categoria_id, mes, limite, estado",
            (usuario.id, datos.categoria_id, datos.mes, a_centimos(datos.limite)),
        ).fetchone()
    return _presupuesto(fila)
