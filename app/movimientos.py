"""Contexto movimientos (dueño de la tabla `movimiento`): registrar y listar ingresos y gastos.

Interfaz pública para otros módulos (ADR-0002): `totales_del_mes` y `gasto_por_categoria`. Solo cuentan
los movimientos `registrado` (un `anulado` no cuenta para el saldo ni para el consumo).

Solo **consulta** `categorias` y `presupuestos` con sus funciones públicas; no modifica sus datos.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.categorias import obtener_categoria
from app.db import transaccion
from app.modelos import (
    PATRON_MES,
    Error,
    Movimiento,
    MovimientoNuevo,
    a_centimos,
    desde_centimos,
)
from app.presupuestos import limite_de
from app.usuarios import Conexion, UsuarioDelToken

router = APIRouter(
    prefix="/movimientos",
    tags=["movimientos"],
    responses={401: {"model": Error, "description": "Sin token válido."}},
)


def rango_del_mes(mes: str) -> tuple[str, str]:
    """('YYYY-MM-01', primer día del mes siguiente): para filtrar `fecha >= ? AND fecha < ?` con índice."""
    anio, numero = map(int, mes.split("-"))
    siguiente = date(anio + numero // 12, numero % 12 + 1, 1)
    return date(anio, numero, 1).isoformat(), siguiente.isoformat()


def _movimiento(fila: sqlite3.Row) -> Movimiento:
    return Movimiento(**(dict(fila) | {"monto": desde_centimos(fila["monto"])}))


def totales_del_mes(conn: sqlite3.Connection, usuario_id: int, mes: str) -> tuple[int, int]:
    """(ingresos, gastos) registrados del usuario en el mes, en céntimos."""
    inicio, fin = rango_del_mes(mes)
    fila = conn.execute(
        "SELECT"
        " coalesce(sum(CASE WHEN tipo = 'ingreso' THEN monto END), 0) AS ingresos,"
        " coalesce(sum(CASE WHEN tipo = 'gasto' THEN monto END), 0) AS gastos"
        " FROM movimiento"
        " WHERE usuario_id = ? AND estado = 'registrado' AND fecha >= ? AND fecha < ?",
        (usuario_id, inicio, fin),
    ).fetchone()
    return fila["ingresos"], fila["gastos"]


def gasto_por_categoria(conn: sqlite3.Connection, usuario_id: int, mes: str) -> dict[int, int]:
    """{categoria_id: gasto registrado del mes en céntimos}, solo categorías con gasto."""
    inicio, fin = rango_del_mes(mes)
    filas = conn.execute(
        "SELECT categoria_id, sum(monto) AS total FROM movimiento"
        " WHERE usuario_id = ? AND tipo = 'gasto' AND estado = 'registrado' AND fecha >= ? AND fecha < ?"
        " GROUP BY categoria_id",
        (usuario_id, inicio, fin),
    ).fetchall()
    return {fila["categoria_id"]: fila["total"] for fila in filas}


@router.get("", response_model=list[Movimiento])
def listar(
    usuario: UsuarioDelToken,
    conn: Conexion,
    mes: Annotated[str | None, Query(pattern=PATRON_MES, description="Filtra por mes (YYYY-MM).")] = None,
) -> list[Movimiento]:
    """Movimientos del usuario actual (incluidos los anulados), del más reciente al más antiguo."""
    inicio, fin = rango_del_mes(mes) if mes else (None, None)
    filas = conn.execute(
        "SELECT id, categoria_id, tipo, monto, fecha, descripcion, estado, creado_en FROM movimiento"
        " WHERE usuario_id = ? AND (? IS NULL OR (fecha >= ? AND fecha < ?))"
        " ORDER BY fecha DESC, id DESC",
        (usuario.id, inicio, inicio, fin),
    ).fetchall()
    return [_movimiento(fila) for fila in filas]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=Movimiento,
    responses={
        404: {"model": Error, "description": "La categoría no existe."},
        409: {"model": Error, "description": "El gasto supera el presupuesto de la categoría en el mes."},
        422: {"description": "Datos inválidos, categoría inactiva o tipo distinto al de la categoría."},
    },
)
def registrar(datos: MovimientoNuevo, usuario: UsuarioDelToken, conn: Conexion) -> Movimiento:
    """Registra un ingreso o un gasto.

    Validar el presupuesto e insertar ocurren en la misma transacción `BEGIN IMMEDIATE`: dos gastos
    simultáneos no pueden pasar juntos el límite.
    """
    monto = a_centimos(datos.monto)
    with transaccion(conn):
        categoria = obtener_categoria(conn, usuario.id, datos.categoria_id)
        if categoria is None:  # también si es de otro usuario: no se revela que existe
            raise HTTPException(status.HTTP_404_NOT_FOUND, "La categoría no existe.")
        if categoria.estado != "activa":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "La categoría está inactiva.")
        if categoria.tipo != datos.tipo:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"La categoría es de tipo '{categoria.tipo}'."
            )
        if datos.tipo == "gasto":
            mes = datos.fecha.isoformat()[:7]
            limite = limite_de(conn, usuario.id, datos.categoria_id, mes)
            if limite is not None:
                gastado = gasto_por_categoria(conn, usuario.id, mes).get(datos.categoria_id, 0)
                if gastado + monto > limite:
                    disponible = desde_centimos(max(limite - gastado, 0))
                    raise HTTPException(
                        status.HTTP_409_CONFLICT,
                        f"El gasto supera el presupuesto de {mes}: quedan {disponible} disponibles.",
                    )
        fila = conn.execute(
            "INSERT INTO movimiento (usuario_id, categoria_id, tipo, monto, fecha, descripcion)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " RETURNING id, categoria_id, tipo, monto, fecha, descripcion, estado, creado_en",
            (usuario.id, datos.categoria_id, datos.tipo, monto, datos.fecha.isoformat(), datos.descripcion),
        ).fetchone()
    return _movimiento(fila)
