"""Contratos de la API (Pydantic): la especificación de lo que entra y sale de cada endpoint.

Leer esto basta para saber qué acepta y qué devuelve la API; FastAPI lo publica también en /docs (OpenAPI).

Convenciones:
- Modelos de **entrada** (`...Nuevo`, `Credenciales`): rechazan campos desconocidos y recortan los espacios
  de los textos (nunca de la contraseña).
- Modelos de **salida**: nunca incluyen `usuario_id` (siempre es el usuario del token) ni hashes de
  contraseñas o tokens.
- **Montos:** en JSON se envían como número o texto con hasta 2 decimales (`12.5`, `"12.50"`) y se devuelven
  como texto con 2 decimales (`"12.50"`), para no perder precisión. En la base se guardan en céntimos
  (`INTEGER`); los routers convierten con `a_centimos` y `desde_centimos`.
- **Fechas:** `YYYY-MM-DD`. **Meses:** `YYYY-MM`. **Instantes:** ISO 8601 en UTC.

Aquí solo se valida la forma de los datos. Las reglas que dependen de la base (categoría de otro usuario,
categoría inactiva, tipo distinto al de la categoría, presupuesto excedido) las aplican los routers.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
)

# --- Tipos comunes --------------------------------------------------------------

TipoMovimiento = Literal["ingreso", "gasto"]
EstadoCategoria = Literal["activa", "inactiva"]
EstadoPresupuesto = Literal["abierto", "cerrado"]
EstadoMovimiento = Literal["registrado", "anulado"]
EstadoConsumo = Literal["dentro_del_limite", "excedido"]

CENTIMOS_POR_UNIDAD = 100
MONTO_MAXIMO = Decimal("999999999.99")

Id = Annotated[int, Field(gt=0, description="Identificador (entero positivo).", examples=[1])]
PATRON_MES = r"^\d{4}-(0[1-9]|1[0-2])$"
Mes = Annotated[str, Field(pattern=PATRON_MES, description="Mes en formato YYYY-MM.", examples=["2026-12"])]
Monto = Annotated[
    Decimal,
    Field(
        gt=0,
        le=MONTO_MAXIMO,
        decimal_places=2,
        description="Monto positivo con hasta 2 decimales.",
        examples=["150.50"],
    ),
]
MontoSalida = Annotated[Decimal, Field(description="Monto con 2 decimales (texto en JSON).", examples=["150.50"])]
Texto = Annotated[str, StringConstraints(strip_whitespace=True)]  # recorta espacios al inicio y al final
NombreUsuario = Annotated[
    Texto,
    Field(
        min_length=1,
        max_length=50,
        description="Nombre de usuario. Único sin distinguir mayúsculas: 'Ana' y 'ana' son el mismo.",
        examples=["ana"],
    ),
]
Nombre = Annotated[Texto, Field(min_length=1, max_length=50, examples=["Comida"])]


def a_centimos(monto: Decimal) -> int:
    """Convierte un monto validado (hasta 2 decimales) a céntimos enteros, sin redondear."""
    centimos = monto * CENTIMOS_POR_UNIDAD
    if centimos != centimos.to_integral_value():
        raise ValueError(f"el monto {monto} tiene más de 2 decimales")
    return int(centimos)


def desde_centimos(centimos: int) -> Decimal:
    """Convierte céntimos enteros a un monto con exactamente 2 decimales."""
    return (Decimal(centimos) / CENTIMOS_POR_UNIDAD).quantize(Decimal("0.01"))


class Entrada(BaseModel):
    """Base de los modelos que llegan del cliente.

    No usa `str_strip_whitespace`: recortaría también las contraseñas. Los campos de texto usan `Texto`.
    """

    model_config = ConfigDict(extra="forbid")


class Salida(BaseModel):
    """Base de los modelos que devuelve la API."""


class Error(Salida):
    """Cuerpo de las respuestas de error (401, 404, 409, 422 de reglas de negocio)."""

    detail: str = Field(description="Explicación del error.", examples=["La categoría no existe."])


# --- Usuarios y sesiones (app/usuarios.py) --------------------------------------


class UsuarioNuevo(Entrada):
    """Entrada de `POST /usuarios` (registro). El nombre de usuario no puede repetirse."""

    nombre_usuario: NombreUsuario
    contrasena: SecretStr = Field(
        min_length=8,
        max_length=128,
        description="Entre 8 y 128 caracteres. Se guarda solo su hash Argon2id; nunca se devuelve.",
        examples=["una-clave-larga"],
    )


class Credenciales(Entrada):
    """Entrada de `POST /sesiones` (inicio de sesión)."""

    nombre_usuario: NombreUsuario
    contrasena: SecretStr = Field(min_length=1, max_length=128, examples=["una-clave-larga"])


class Usuario(Salida):
    """Usuario registrado. No incluye el hash de la contraseña."""

    id: Id
    nombre_usuario: str = Field(examples=["ana"])
    creado_en: datetime


class Sesion(Salida):
    """Respuesta de `POST /sesiones`. El token se muestra solo esta vez: en la base se guarda su hash.

    Se envía en cada petición como `Authorization: Bearer <token>`.
    """

    token: str = Field(repr=False, description="Token opaco de la sesión.")
    tipo: Literal["bearer"] = "bearer"
    expira_en: datetime


# --- Categorías (app/categorias.py) ---------------------------------------------


class CategoriaNueva(Entrada):
    """Entrada para crear una categoría. El usuario no puede repetir nombre y tipo."""

    nombre: Nombre
    tipo: TipoMovimiento = Field(description="Una categoría es solo de ingresos o solo de gastos.")


class Categoria(Salida):
    """Categoría del usuario actual. Una `inactiva` no acepta movimientos nuevos."""

    id: Id
    nombre: str = Field(examples=["Comida"])
    tipo: TipoMovimiento
    estado: EstadoCategoria


# --- Presupuestos (app/presupuestos.py) -----------------------------------------


class PresupuestoNuevo(Entrada):
    """Entrada para fijar el límite de gasto de una categoría en un mes.

    Solo para categorías de gasto. 409 si ya hay un presupuesto para esa categoría y mes.
    """

    categoria_id: Id
    mes: Mes
    limite: Monto


class Presupuesto(Salida):
    """Presupuesto mensual. Uno `cerrado` no se edita."""

    id: Id
    categoria_id: Id
    mes: Mes
    limite: MontoSalida
    estado: EstadoPresupuesto


# --- Movimientos (app/movimientos.py) -------------------------------------------


class MovimientoNuevo(Entrada):
    """Entrada para registrar un ingreso o un gasto.

    404 si la categoría no existe o es de otro usuario; 422 si está inactiva o su tipo no coincide;
    409 si un gasto supera el presupuesto de su categoría en el mes.
    """

    categoria_id: Id
    tipo: TipoMovimiento = Field(description="Debe ser igual al tipo de la categoría.")
    monto: Monto
    fecha: date = Field(description="Fecha del movimiento (YYYY-MM-DD).", examples=["2026-12-06"])
    descripcion: Texto | None = Field(default=None, max_length=200, examples=["Almuerzo"])

    @field_validator("descripcion")
    @classmethod
    def _vacia_es_none(cls, valor: str | None) -> str | None:
        return valor or None


class Movimiento(Salida):
    """Movimiento registrado. Uno `anulado` no cuenta para el saldo ni para el consumo."""

    id: Id
    categoria_id: Id
    tipo: TipoMovimiento
    monto: MontoSalida
    fecha: date
    descripcion: str | None
    estado: EstadoMovimiento
    creado_en: datetime


# --- Resumen (app/resumen.py, solo lectura) -------------------------------------


class GastoCategoria(Salida):
    """Gasto registrado del mes en una categoría de gasto, frente a su presupuesto si lo tiene."""

    categoria_id: Id
    nombre: str
    gastado: MontoSalida
    limite: MontoSalida | None = Field(description="null si la categoría no tiene presupuesto ese mes.")
    consumo: EstadoConsumo | None = Field(description="null si la categoría no tiene presupuesto ese mes.")


class Resumen(Salida):
    """Saldo del mes del usuario actual y gasto por categoría. Se calcula, no se guarda."""

    mes: Mes
    ingresos: MontoSalida
    gastos: MontoSalida
    saldo: MontoSalida = Field(description="ingresos - gastos. Puede ser negativo.", examples=["-20.00"])
    gastos_por_categoria: list[GastoCategoria]
