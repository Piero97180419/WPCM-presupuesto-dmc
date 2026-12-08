"""Servidor MCP "presupuesto-contexto": búsqueda por significado en el código y la documentación del repo.

Una herramienta, `buscar_codigo`, que reutiliza `buscar()` de rag/buscar.py sobre el índice de Chroma
(.chroma/, colección "codigo"). Requiere el grupo opcional "rag" (poetry install --with rag) y el índice
(poetry run python rag/indexar.py).

SDK de MCP serie 2.x (`MCPServer`); no usar `mcp.server.fastmcp` ni `FastMCP`, que son de la 1.x.

Uso (stdio; lo lanza el cliente MCP):
    poetry run python mcp_servers/rag_server.py

Con stdio, stdout es el canal del protocolo: nada se escribe con print(); el registro va a stderr.
"""

import logging
import sys
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:  # para importar rag/ cuando se lanza como script
    sys.path.insert(0, str(RAIZ))

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from rag.buscar import buscar

CANTIDAD_MINIMA, CANTIDAD_MAXIMA = 1, 8

# En Windows stderr sale en cp1252 si está redirigido: las tildes llegarían rotas al cliente MCP.
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
logging.basicConfig(
    stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s presupuesto-contexto: %(message)s"
)
log = logging.getLogger("presupuesto-contexto")

servidor = MCPServer(
    name="presupuesto-contexto",
    instructions=(
        "Búsqueda por significado en el código y la documentación de Presupuesto-DMC. "
        "Úsala para ubicar dónde está algo (una regla, una validación, una decisión) antes de leer el archivo. "
        "Acepta preguntas en español o en inglés."
    ),
)


@servidor.tool()
def buscar_codigo(consulta: str, cantidad: int = 4) -> list[dict[str, Any]]:
    """Busca por significado en el código y la documentación del proyecto Presupuesto-DMC.

    Args:
        consulta: qué buscar, en lenguaje natural (español o inglés),
            por ejemplo "dónde se valida el límite del presupuesto".
        cantidad: cuántos resultados devolver, entre 1 y 8 (por defecto 4; si piden más, se dan 8).

    Devuelve, del más al menos parecido, por cada fragmento: ruta, líneas (inicio y fin), nombre (función, clase
    o sección), tipo (python | markdown), distancia (coseno: menor = más parecido) y el fragmento de texto.
    Error si todavía no hay índice (ejecuta poetry run python rag/indexar.py) o falta el grupo "rag".
    """
    cantidad = max(CANTIDAD_MINIMA, min(CANTIDAD_MAXIMA, cantidad))
    try:
        resultados = buscar(consulta, cantidad)
    except RuntimeError as error:
        log.warning("buscar_codigo sin índice: %s", error)
        raise ToolError(str(error)) from None
    except ImportError:
        raise ToolError("Falta el grupo opcional 'rag'. Instálalo con: poetry install --with rag") from None
    log.info("buscar_codigo %r: %d resultados", consulta, len(resultados))  # la consulta, no los fragmentos
    return resultados


if __name__ == "__main__":
    log.info("raíz %s · stdio", RAIZ)
    servidor.run("stdio")
