"""Servidor MCP "presupuesto-archivos": lectura de archivos del repositorio, de solo lectura.

Da a un agente dos herramientas, `listar_archivos` y `leer_archivo`, limitadas a la carpeta del
proyecto (`RAIZ`) y sin acceso a lo protegido (`BLOQUEADOS`: secretos, datos personales, la base,
el historial de git y el entorno virtual).

SDK de MCP serie 2.x (`MCPServer`); no usar `mcp.server.fastmcp` ni `FastMCP`, que son de la 1.x.

Uso:
    poetry run python mcp_servers/fs_server.py          # stdio (lo lanza el cliente MCP)
    poetry run python mcp_servers/fs_server.py --http   # streamable-http en http://127.0.0.1:8765/mcp

Con stdio, stdout es el canal del protocolo: nada se escribe con print(); el registro va a stderr.
"""

import logging
import os
import sys
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

RAIZ = Path(os.environ.get("FS_RAIZ") or Path(__file__).resolve().parents[1]).resolve()
BLOQUEADOS = {".env", ".git", ".venv", "data", ".chroma", "logs", "__pycache__"}
TAMANO_MAXIMO = 100_000  # bytes
HOST, PUERTO = "127.0.0.1", 8765

# Windows y macOS no distinguen mayúsculas en los nombres: "DATA" o ".ENV" son lo mismo que "data" o ".env".
_BLOQUEADOS_CASEFOLD = {nombre.casefold() for nombre in BLOQUEADOS}

# En Windows stderr sale en cp1252 si está redirigido: "raíz" llegaría como "ra�z" al cliente MCP.
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
logging.basicConfig(
    stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s presupuesto-archivos: %(message)s"
)
log = logging.getLogger("presupuesto-archivos")

servidor = MCPServer(
    name="presupuesto-archivos",
    instructions=(
        "Lectura de archivos del proyecto Presupuesto-DMC (código, pruebas, documentación). "
        "Solo lectura y solo dentro del proyecto. No hay acceso a .env, data/, .git ni .venv: "
        "los datos de un usuario se consultan con la API, no con archivos."
    ),
)


def _esta_bloqueado(nombre: str) -> bool:
    return nombre.casefold() in _BLOQUEADOS_CASEFOLD


def _ruta_segura(relativa: str) -> Path:
    """Convierte una ruta relativa a RAIZ en una ruta absoluta permitida, o lanza ToolError.

    Resuelve `..` y enlaces simbólicos antes de comprobar nada, así que ni `../` ni un enlace que apunte
    afuera sirven para salir del proyecto. Una ruta absoluta también se acepta solo si queda dentro de RAIZ.
    """
    ruta = (RAIZ / relativa).resolve()
    if not ruta.is_relative_to(RAIZ):
        log.warning("acceso denegado (fuera del proyecto): %r", relativa)
        raise ToolError(f"Acceso denegado: '{relativa}' está fuera del proyecto")
    if any(_esta_bloqueado(parte) for parte in ruta.relative_to(RAIZ).parts):
        log.warning("acceso denegado (protegido): %r", relativa)
        raise ToolError(f"Acceso denegado: '{relativa}' es una carpeta o archivo protegido")
    return ruta


@servidor.tool()
def listar_archivos(carpeta: str = ".") -> list[str]:
    """Lista el contenido de una carpeta del proyecto Presupuesto-DMC.

    Args:
        carpeta: ruta relativa a la raíz del proyecto, con "/" como separador
            (por ejemplo ".", "app", "docs/adr"). Por defecto, la raíz.

    Devuelve los nombres ordenados alfabéticamente; las carpetas terminan en "/" (por ejemplo "app/").
    No muestra lo protegido (.env, .git, .venv, data, .chroma, logs, __pycache__).
    Para ver el contenido de una subcarpeta, vuelve a llamar con su ruta (por ejemplo "app/" → "app").
    Error si la carpeta no existe, no es una carpeta, está fuera del proyecto o está protegida.
    """
    ruta = _ruta_segura(carpeta)
    if not ruta.is_dir():
        raise ToolError(f"No existe la carpeta '{carpeta}'" if not ruta.exists() else f"'{carpeta}' no es una carpeta")
    nombres = sorted(
        (f"{hijo.name}/" if hijo.is_dir() else hijo.name) for hijo in ruta.iterdir() if not _esta_bloqueado(hijo.name)
    )
    log.info("listar_archivos %r: %d entradas", carpeta, len(nombres))
    return nombres


@servidor.tool()
def leer_archivo(ruta: str) -> str:
    """Lee un archivo de texto del proyecto Presupuesto-DMC y devuelve su contenido completo.

    Args:
        ruta: ruta relativa a la raíz del proyecto, con "/" como separador
            (por ejemplo "AGENTS.md", "app/main.py", "docs/adr/0003-migrations.md").
            Usa `listar_archivos` para encontrarla.

    Solo archivos de texto UTF-8 de hasta 100 000 bytes.
    Error si el archivo no existe, es una carpeta, es más grande que el límite, no es texto UTF-8,
    está fuera del proyecto o está protegido (.env, .git, .venv, data, .chroma, logs, __pycache__).
    """
    archivo = _ruta_segura(ruta)
    if not archivo.exists():
        raise ToolError(f"No existe el archivo '{ruta}'")
    if not archivo.is_file():
        raise ToolError(f"'{ruta}' no es un archivo (¿es una carpeta? usa listar_archivos)")
    tamano = archivo.stat().st_size
    if tamano > TAMANO_MAXIMO:
        raise ToolError(f"'{ruta}' es demasiado grande: {tamano} bytes (máximo {TAMANO_MAXIMO})")
    try:
        texto = archivo.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise ToolError(f"'{ruta}' no es un archivo de texto UTF-8") from None
    log.info("leer_archivo %r: %d bytes", ruta, tamano)  # solo la ruta y el tamaño, nunca el contenido
    return texto


def main(argumentos: list[str]) -> None:
    if "--http" in argumentos:
        # uvicorn manda su registro de accesos a stdout por defecto: todo el registro va a stderr.
        import uvicorn.config

        uvicorn.config.LOGGING_CONFIG["handlers"]["access"]["stream"] = "ext://sys.stderr"
        log.info("raíz %s · streamable-http en http://%s:%d/mcp", RAIZ, HOST, PUERTO)
        servidor.run("streamable-http", host=HOST, port=PUERTO)
    else:
        log.info("raíz %s · stdio", RAIZ)
        servidor.run("stdio")


if __name__ == "__main__":
    main(sys.argv[1:])
