"""Contexto usuarios (dueño de las tablas `usuario` y `sesion`): registro, inicio y cierre de sesión.

Interfaz pública para los demás módulos: la dependencia `usuario_actual`, que valida el token
`Authorization: Bearer` y devuelve el `UsuarioActual`, o responde 401. Además, `purgar_sesiones_vencidas`,
que `main.py` llama al arrancar.

Seguridad (ADR-0001):
- Contraseñas: solo su hash Argon2id. Tokens: aleatorios (`secrets`); en la base solo su SHA-256.
- Ni contraseñas ni tokens se registran en logs ni se devuelven, salvo el token al iniciar sesión.
- Las rutas con credenciales (registro e inicio de sesión) aceptan como máximo 30 peticiones por minuto por IP
  y por nombre de usuario; si se supera, 409 con `Retry-After` (ADR-0004).
- Una sesión vencida se borra, igual que una cerrada: al intentar usarla, al iniciar sesión su dueño y al
  arrancar la API.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db import get_conn
from app.limites import (
    MAXIMO_PETICIONES,
    LimitadorDePeticiones,
    segundos_para_reintentar,
)
from app.modelos import Credenciales, Error, Sesion, Usuario, UsuarioNuevo

router = APIRouter(tags=["usuarios"])  # sin prefijo común: publica /usuarios y /sesiones

DURACION_SESION = timedelta(hours=24)
FORMATO_INSTANTE = "%Y-%m-%dT%H:%M:%SZ"  # el mismo que usa el esquema (UTC)

_hasher = PasswordHasher()  # Argon2id con los parámetros recomendados por argon2-cffi
# Hash de una contraseña cualquiera: si el usuario no existe, se verifica contra él para que la
# respuesta tarde lo mismo y no revele qué nombres de usuario existen.
_HASH_SEÑUELO = _hasher.hash(secrets.token_urlsafe(16))
_bearer = HTTPBearer(auto_error=False, description="Token de `POST /sesiones`.")
_limitador = LimitadorDePeticiones()  # rutas con credenciales: por IP y por nombre de usuario (ADR-0004)

Conexion = Annotated[sqlite3.Connection, Depends(get_conn)]


@dataclass(frozen=True)
class UsuarioActual:
    id: int
    nombre_usuario: str
    sesion_id: int


def _ahora() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _instante(momento: datetime) -> str:
    return momento.strftime(FORMATO_INSTANTE)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _no_autorizado(detalle: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detalle, headers={"WWW-Authenticate": "Bearer"})


def _verificar_limite(request: Request, nombre_usuario: str) -> None:
    """409 si esta IP o este nombre de usuario ya hicieron 30 peticiones con credenciales en el último minuto."""
    ip = request.client.host if request.client else "desconocida"
    espera = _limitador.intentar([f"ip:{ip}", f"usuario:{nombre_usuario.casefold()}"])
    if espera is not None:
        segundos = segundos_para_reintentar(espera)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Demasiadas peticiones: máximo {MAXIMO_PETICIONES} por minuto por usuario y por IP."
            f" Intenta de nuevo en {segundos} s.",
            headers={"Retry-After": str(segundos)},
        )


def purgar_sesiones_vencidas(conn: sqlite3.Connection) -> int:
    """Borra las sesiones vencidas de todos los usuarios. Mantenimiento al arrancar (no es una consulta de
    datos de un usuario: no devuelve nada). Devuelve cuántas borró."""
    return conn.execute("DELETE FROM sesion WHERE expira_en <= ?", (_instante(_ahora()),)).rowcount


def usuario_actual(
    conn: Conexion,
    credenciales: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> UsuarioActual:
    """Dependencia: el usuario dueño del token. 401 si el token falta, no existe o venció.

    Una sesión vencida se borra al intentar usarla, igual que al cerrar sesión.
    """
    if credenciales is None:
        raise _no_autorizado("Falta el token: envía Authorization: Bearer <token>.")
    fila = conn.execute(
        "SELECT u.id, u.nombre_usuario, s.id AS sesion_id, s.expira_en"
        " FROM sesion AS s JOIN usuario AS u ON u.id = s.usuario_id"
        " WHERE s.token_hash = ?",
        (_hash_token(credenciales.credentials),),
    ).fetchone()
    if fila is not None and fila["expira_en"] <= _instante(_ahora()):
        conn.execute("DELETE FROM sesion WHERE id = ? AND usuario_id = ?", (fila["sesion_id"], fila["id"]))
        fila = None
    if fila is None:
        raise _no_autorizado("Token inválido o sesión vencida: inicia sesión de nuevo.")
    return UsuarioActual(id=fila["id"], nombre_usuario=fila["nombre_usuario"], sesion_id=fila["sesion_id"])


UsuarioDelToken = Annotated[UsuarioActual, Depends(usuario_actual)]


@router.post(
    "/usuarios",
    status_code=status.HTTP_201_CREATED,
    response_model=Usuario,
    responses={
        409: {"model": Error, "description": "El nombre de usuario ya existe, o demasiadas peticiones (ADR-0004)."}
    },
)
def registrar(datos: UsuarioNuevo, conn: Conexion, request: Request) -> Usuario:
    """Registra un usuario. Público. Máximo 30 peticiones por minuto por IP y por nombre de usuario."""
    _verificar_limite(request, datos.nombre_usuario)  # antes de Argon2: frena ráfagas que agotan memoria
    hash_contrasena = _hasher.hash(datos.contrasena.get_secret_value())
    try:
        fila = conn.execute(
            "INSERT INTO usuario (nombre_usuario, hash_contrasena) VALUES (?, ?)"
            " RETURNING id, nombre_usuario, creado_en",
            (datos.nombre_usuario, hash_contrasena),
        ).fetchone()
    except sqlite3.IntegrityError as error:
        if "UNIQUE" not in str(error):
            raise
        # Decisión: el registro sí avisa que el nombre ya existe (revela que está en uso), aunque el inicio de
        # sesión no distinga usuario inexistente de contraseña incorrecta.
        raise HTTPException(status.HTTP_409_CONFLICT, "El nombre de usuario ya existe.") from None
    return Usuario(**dict(fila))


@router.post(
    "/sesiones",
    status_code=status.HTTP_201_CREATED,
    response_model=Sesion,
    responses={
        401: {"model": Error, "description": "Usuario o contraseña incorrectos."},
        409: {"model": Error, "description": "Demasiadas peticiones: espera lo que indica Retry-After (ADR-0004)."},
    },
)
def iniciar_sesion(datos: Credenciales, conn: Conexion, request: Request) -> Sesion:
    """Inicia sesión y devuelve el token. Público. El token se muestra solo esta vez.

    Máximo 30 peticiones por minuto por IP y por nombre de usuario (cuentan también las fallidas).
    """
    _verificar_limite(request, datos.nombre_usuario)
    fila = conn.execute(
        "SELECT id, hash_contrasena FROM usuario WHERE nombre_usuario = ?", (datos.nombre_usuario,)
    ).fetchone()
    contrasena = datos.contrasena.get_secret_value()
    try:
        _hasher.verify(fila["hash_contrasena"] if fila else _HASH_SEÑUELO, contrasena)
        valida = fila is not None
    except (VerificationError, InvalidHashError):
        valida = False
    if not valida:
        raise _no_autorizado("Usuario o contraseña incorrectos.")

    if _hasher.check_needs_rehash(fila["hash_contrasena"]):  # parámetros de Argon2 más nuevos
        conn.execute(
            "UPDATE usuario SET hash_contrasena = ? WHERE id = ?", (_hasher.hash(contrasena), fila["id"])
        )

    creada = _ahora()
    conn.execute(  # las sesiones vencidas de este usuario se borran, como las cerradas
        "DELETE FROM sesion WHERE usuario_id = ? AND expira_en <= ?", (fila["id"], _instante(creada))
    )
    token = secrets.token_urlsafe(32)
    expira = creada + DURACION_SESION
    conn.execute(
        "INSERT INTO sesion (usuario_id, token_hash, creada_en, expira_en) VALUES (?, ?, ?, ?)",
        (fila["id"], _hash_token(token), _instante(creada), _instante(expira)),
    )
    return Sesion(token=token, expira_en=expira)


@router.delete(
    "/sesiones/actual",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"model": Error, "description": "Sin token válido."}},
)
def cerrar_sesion(usuario: UsuarioDelToken, conn: Conexion) -> Response:
    """Cierra la sesión del token enviado: se borra y el token deja de servir al momento."""
    conn.execute("DELETE FROM sesion WHERE id = ? AND usuario_id = ?", (usuario.sesion_id, usuario.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
