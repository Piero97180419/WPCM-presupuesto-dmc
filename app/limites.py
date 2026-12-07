"""Límite de peticiones por ventana deslizante, en memoria (ADR-0004).

Se usa en las rutas que reciben credenciales (`POST /sesiones`, `POST /usuarios`): frena la fuerza bruta de
contraseñas y evita que una ráfaga de peticiones agote memoria con Argon2id (64 MiB por cálculo).

En memoria y por proceso: alcanza para el único proceso de la API (ADR-0001). Si se levantan varios
procesos, cada uno lleva su propia cuenta y el límite real se multiplica.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable

MAXIMO_PETICIONES = 30
VENTANA_SEGUNDOS = 60.0


class LimitadorDePeticiones:
    """Permite como máximo `maximo` peticiones por clave en los últimos `ventana` segundos."""

    def __init__(
        self,
        maximo: int = MAXIMO_PETICIONES,
        ventana: float = VENTANA_SEGUNDOS,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self.maximo = maximo
        self.ventana = ventana
        self._reloj = reloj
        self._peticiones: dict[str, deque[float]] = {}
        self._ultima_limpieza = reloj()
        self._candado = threading.Lock()  # FastAPI atiende las rutas síncronas en varios hilos

    def intentar(self, claves: Iterable[str]) -> float | None:
        """Registra una petición en todas las `claves` si ninguna llegó al máximo.

        Devuelve None si se permite, o los segundos que faltan para poder reintentar si alguna clave ya
        llegó al límite. Una petición rechazada no se cuenta.
        """
        claves = list(dict.fromkeys(claves))
        with self._candado:
            ahora = self._reloj()
            self._limpiar(ahora)
            espera = 0.0
            for clave in claves:
                marcas = self._vigentes(clave, ahora)
                if len(marcas) >= self.maximo:
                    espera = max(espera, marcas[0] + self.ventana - ahora)
            if espera > 0:
                return espera
            for clave in claves:
                self._peticiones.setdefault(clave, deque()).append(ahora)
            return None

    def _limpiar(self, ahora: float) -> None:
        """Una vez por ventana, borra las claves sin peticiones vigentes: así no crece la memoria con claves
        que no vuelven a usarse (por ejemplo, nombres de usuario inventados)."""
        if ahora - self._ultima_limpieza < self.ventana:
            return
        self._ultima_limpieza = ahora
        for clave in [c for c, marcas in self._peticiones.items() if marcas[-1] <= ahora - self.ventana]:
            del self._peticiones[clave]

    def _vigentes(self, clave: str, ahora: float) -> deque[float]:
        """Marcas de `clave` dentro de la ventana; borra las viejas y las claves que quedan vacías."""
        marcas = self._peticiones.get(clave, deque())
        while marcas and marcas[0] <= ahora - self.ventana:
            marcas.popleft()
        if not marcas:
            self._peticiones.pop(clave, None)
        return marcas


def segundos_para_reintentar(espera: float) -> int:
    """Valor de la cabecera Retry-After: segundos enteros, al menos 1."""
    return max(1, math.ceil(espera))
