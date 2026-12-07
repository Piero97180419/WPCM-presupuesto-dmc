"""Cliente MCP de prueba, sin agente: lista las herramientas de un servidor y, si se pide, llama a una.

Uso:
    poetry run python scripts/probar_mcp.py <servidor> [herramienta] [clave=valor ...]

    <servidor>   URL (empieza con http) de un servidor streamable-http, por ejemplo http://127.0.0.1:8765/mcp,
                 o ruta de un archivo .py, que se lanza por stdio con el mismo Python que ejecuta este script.
    clave=valor  argumentos de la herramienta. El valor se interpreta como JSON si se puede (números, true,
                 listas…) y si no, como texto: `ruta=AGENTS.md` → "AGENTS.md", `n=3` → 3.

Ejemplos:
    poetry run python scripts/probar_mcp.py mcp_servers/fs_server.py
    poetry run python scripts/probar_mcp.py mcp_servers/fs_server.py leer_archivo ruta=AGENTS.md
    poetry run python scripts/probar_mcp.py http://127.0.0.1:8765/mcp listar_archivos carpeta=app

SDK de MCP serie 2.x (`mcp.Client`). Solo corre dentro del entorno de Poetry (.venv del proyecto).
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

import anyio
from mcp import Client, StdioServerParameters

RAIZ = Path(__file__).resolve().parents[1]
VENV_POETRY = RAIZ / ".venv"  # poetry.toml: virtualenvs.in-project = true
COMANDO = "poetry run python scripts/probar_mcp.py <servidor> [herramienta] [clave=valor ...]"


def en_entorno_poetry() -> bool:
    """True si el intérprete actual es el del .venv de Poetry de este proyecto."""
    return os.path.normcase(Path(sys.prefix).resolve()) == os.path.normcase(VENV_POETRY.resolve())


def interpretar_argumentos(pares: list[str]) -> dict[str, Any]:
    """`["ruta=AGENTS.md", "n=3"]` → `{"ruta": "AGENTS.md", "n": 3}`. Corta en el primer "=": el valor puede tener "="."""
    argumentos: dict[str, Any] = {}
    for par in pares:
        clave, separador, valor = par.partition("=")
        if not separador or not clave:
            raise ValueError(f"Argumento inválido {par!r}: usa clave=valor")
        try:
            argumentos[clave] = json.loads(valor)
        except json.JSONDecodeError:
            argumentos[clave] = valor
    return argumentos


def destino(servidor: str) -> str | StdioServerParameters:
    """Una URL http(s) se usa tal cual; un .py se lanza como proceso hijo por stdio con este mismo Python."""
    if servidor.lower().startswith("http"):
        return servidor
    archivo = Path(servidor).resolve()
    if not archivo.is_file():
        raise FileNotFoundError(f"No existe el servidor {servidor!r}")
    # sys.executable: el Python del .venv, el mismo en Windows y macOS (sin depender de "python" o "python3").
    return StdioServerParameters(command=sys.executable, args=[str(archivo)])


def texto_de(bloque: Any) -> str:
    return bloque.text if getattr(bloque, "type", None) == "text" else bloque.model_dump_json(exclude_none=True)


async def probar(servidor: str, herramienta: str | None, argumentos: dict[str, Any]) -> None:
    async with Client(destino(servidor), read_timeout_seconds=30) as cliente:
        herramientas = [h.name for h in (await cliente.list_tools()).tools]
        print(f"Herramientas: {herramientas}")
        if herramienta is None:
            return
        resultado = await cliente.call_tool(herramienta, argumentos)
        print(f"¿Error?: {resultado.is_error}")
        for bloque in resultado.content:
            print(texto_de(bloque))


def main(argv: list[str] | None = None) -> int:
    if not en_entorno_poetry():
        print(
            f"Este script debe ejecutarse con Poetry (intérprete actual: {sys.executable}).\n"
            f"Usa: {COMANDO}   (si es la primera vez: poetry install)",
            file=sys.stderr,
        )
        return 1
    # En Windows la consola puede no ser UTF-8: sin esto, "¿Error?" o un texto con tildes fallaría al imprimirse.
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")

    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    servidor, herramienta, pares = argv[0], (argv[1] if len(argv) > 1 else None), argv[2:]
    try:
        anyio.run(probar, servidor, herramienta, interpretar_argumentos(pares))
    except (ValueError, FileNotFoundError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
