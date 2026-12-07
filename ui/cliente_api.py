"""Cliente HTTP de la API de Presupuesto-DMC para la pantalla Streamlit.

La pantalla nunca toca SQLite: todo pasa por aquí, vía HTTP con el token del usuario
(`Authorization: Bearer`). URL de la API: `$PRESUPUESTO_API_URL` (por defecto http://127.0.0.1:8000).
"""

from __future__ import annotations

import os
from decimal import Decimal
from functools import cache
from typing import Any

import httpx

URL_POR_DEFECTO = "http://127.0.0.1:8000"
COMANDO_API = "poetry run uvicorn app.main:app --reload"


class ErrorAPI(Exception):
    """La API respondió con error (o no respondió). `estado` es el código HTTP; 0 si no hubo conexión."""

    def __init__(self, estado: int, detalle: str) -> None:
        super().__init__(detalle)
        self.estado = estado
        self.detalle = detalle


@cache
def obtener_http() -> httpx.Client:
    """Cliente HTTP compartido (reutiliza conexiones). Las pruebas lo reemplazan por un TestClient."""
    return httpx.Client(base_url=os.environ.get("PRESUPUESTO_API_URL", URL_POR_DEFECTO), timeout=10)


def _detalle(respuesta: httpx.Response) -> str:
    """Mensaje legible del error: `detail` de la API, o la lista de errores de validación de FastAPI."""
    try:
        detalle = respuesta.json().get("detail")
    except ValueError:
        return f"Error {respuesta.status_code} de la API."
    if isinstance(detalle, list):  # 422 de validación: [{"loc": [...], "msg": "..."}]
        return "; ".join(f"{e.get('loc', ['?'])[-1]}: {e.get('msg', '')}" for e in detalle)
    return str(detalle or f"Error {respuesta.status_code} de la API.")


def _monto(valor: Decimal | float | str) -> str:
    """Monto como texto con 2 decimales, el formato que acepta la API sin perder precisión."""
    return f"{Decimal(str(valor)):.2f}"


class ClienteAPI:
    """Operaciones de la API. Con `token=None` solo sirven registrar e iniciar sesión."""

    def __init__(self, http: httpx.Client, token: str | None = None) -> None:
        self._http = http
        self.token = token

    def _pedir(self, metodo: str, ruta: str, **opciones: Any) -> Any:
        cabeceras = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            respuesta = self._http.request(metodo, ruta, headers=cabeceras, **opciones)
        except httpx.TransportError:
            raise ErrorAPI(
                0, f"No se pudo conectar con la API en {self._http.base_url}. ¿Está levantada? ({COMANDO_API})"
            ) from None
        if respuesta.status_code >= 400:
            raise ErrorAPI(respuesta.status_code, _detalle(respuesta))
        return respuesta.json() if respuesta.content else None

    # --- Usuarios y sesiones ---------------------------------------------------------

    def registrar(self, nombre_usuario: str, contrasena: str) -> dict:
        return self._pedir("POST", "/usuarios", json={"nombre_usuario": nombre_usuario, "contrasena": contrasena})

    def iniciar_sesion(self, nombre_usuario: str, contrasena: str) -> str:
        """Devuelve el token y lo guarda en el cliente."""
        sesion = self._pedir("POST", "/sesiones", json={"nombre_usuario": nombre_usuario, "contrasena": contrasena})
        self.token = sesion["token"]
        return self.token

    def cerrar_sesion(self) -> None:
        try:
            self._pedir("DELETE", "/sesiones/actual")
        finally:
            self.token = None

    # --- Categorías, presupuestos, movimientos y resumen -----------------------------

    def categorias(self, tipo: str | None = None) -> list[dict]:
        return self._pedir("GET", "/categorias", params={"tipo": tipo} if tipo else None)

    def crear_categoria(self, nombre: str, tipo: str) -> dict:
        return self._pedir("POST", "/categorias", json={"nombre": nombre, "tipo": tipo})

    def presupuestos(self, mes: str | None = None) -> list[dict]:
        return self._pedir("GET", "/presupuestos", params={"mes": mes} if mes else None)

    def crear_presupuesto(self, categoria_id: int, mes: str, limite: Decimal | float | str) -> dict:
        cuerpo = {"categoria_id": categoria_id, "mes": mes, "limite": _monto(limite)}
        return self._pedir("POST", "/presupuestos", json=cuerpo)

    def movimientos(self, mes: str | None = None) -> list[dict]:
        return self._pedir("GET", "/movimientos", params={"mes": mes} if mes else None)

    def registrar_movimiento(
        self,
        categoria_id: int,
        tipo: str,
        monto: Decimal | float | str,
        fecha: str,
        descripcion: str | None = None,
    ) -> dict:
        cuerpo = {
            "categoria_id": categoria_id,
            "tipo": tipo,
            "monto": _monto(monto),
            "fecha": fecha,
            "descripcion": descripcion or None,
        }
        return self._pedir("POST", "/movimientos", json=cuerpo)

    def resumen(self, mes: str) -> dict:
        return self._pedir("GET", "/resumen", params={"mes": mes})
