"""Contexto categorías (dueño de la tabla `categoria`): listar y crear las del usuario actual.

Interfaz pública para otros módulos (ADR-0002): `obtener_categoria` y `listar_categorias`. Reciben la
conexión para poder usarse dentro de la transacción de quien las llama.
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException, status

from app.modelos import Categoria, CategoriaNueva, Error, TipoMovimiento
from app.usuarios import Conexion, UsuarioDelToken

router = APIRouter(
    prefix="/categorias",
    tags=["categorias"],
    responses={401: {"model": Error, "description": "Sin token válido."}},
)


def obtener_categoria(conn: sqlite3.Connection, usuario_id: int, categoria_id: int) -> Categoria | None:
    """La categoría si existe y es del usuario; si no, None (el que llama responde 404)."""
    fila = conn.execute(
        "SELECT id, nombre, tipo, estado FROM categoria WHERE id = ? AND usuario_id = ?",
        (categoria_id, usuario_id),
    ).fetchone()
    return Categoria(**dict(fila)) if fila else None


def listar_categorias(
    conn: sqlite3.Connection, usuario_id: int, tipo: TipoMovimiento | None = None
) -> list[Categoria]:
    """Categorías del usuario ordenadas por nombre; solo las de `tipo` si se indica."""
    filas = conn.execute(
        "SELECT id, nombre, tipo, estado FROM categoria"
        " WHERE usuario_id = ? AND (? IS NULL OR tipo = ?) ORDER BY nombre, id",
        (usuario_id, tipo, tipo),
    ).fetchall()
    return [Categoria(**dict(fila)) for fila in filas]


@router.get("", response_model=list[Categoria])
def listar(usuario: UsuarioDelToken, conn: Conexion, tipo: TipoMovimiento | None = None) -> list[Categoria]:
    """Categorías del usuario actual; `?tipo=ingreso|gasto` filtra por tipo."""
    return listar_categorias(conn, usuario.id, tipo)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=Categoria,
    responses={409: {"model": Error, "description": "Ya tienes una categoría con ese nombre y tipo."}},
)
def crear(datos: CategoriaNueva, usuario: UsuarioDelToken, conn: Conexion) -> Categoria:
    """Crea una categoría activa del usuario actual."""
    try:
        fila = conn.execute(
            "INSERT INTO categoria (usuario_id, nombre, tipo) VALUES (?, ?, ?) RETURNING id, nombre, tipo, estado",
            (usuario.id, datos.nombre, datos.tipo),
        ).fetchone()
    except sqlite3.IntegrityError as error:
        if "UNIQUE" not in str(error):
            raise
        raise HTTPException(status.HTTP_409_CONFLICT, "Ya tienes una categoría con ese nombre y tipo.") from None
    return Categoria(**dict(fila))
