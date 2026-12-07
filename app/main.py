"""Arranque de la API: crea la app FastAPI, aplica las migraciones e incluye un router por contexto."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import categorias, movimientos, presupuestos, resumen, usuarios
from app.db import conectar, inicializar


@asynccontextmanager
async def _ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
    inicializar()  # pone la base al día (ADR-0003) antes de atender peticiones
    conn = conectar()
    try:
        usuarios.purgar_sesiones_vencidas(conn)  # las vencidas se borran, como las cerradas
    finally:
        conn.close()
    yield


app = FastAPI(
    title="Presupuesto-DMC",
    description="Presupuesto personal multiusuario: ingresos, gastos por categoría y saldo del mes.",
    version="0.1.0",
    lifespan=_ciclo_de_vida,
)


@app.exception_handler(RequestValidationError)
async def _error_de_validacion(_: Request, error: RequestValidationError) -> JSONResponse:
    """422 como el de FastAPI, pero sin el campo `input`: nunca devuelve lo recibido (p. ej. la contraseña)."""
    errores = [{clave: valor for clave, valor in e.items() if clave != "input"} for e in error.errors()]
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content={"detail": jsonable_encoder(errores)})


for modulo in (usuarios, categorias, presupuestos, movimientos, resumen):
    app.include_router(modulo.router)


@app.get("/salud", tags=["salud"])
def salud() -> dict[str, str]:
    """Comprueba que la API responde. Público."""
    return {"estado": "ok"}
