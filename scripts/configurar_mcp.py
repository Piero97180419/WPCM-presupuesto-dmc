"""Genera la configuración MCP del proyecto para cada agente, con los servidores de mcp_servers/ que existan.

Uso:
    poetry run python scripts/configurar_mcp.py

Escribe (todos están en .gitignore: llevan rutas absolutas de esta máquina):
    .mcp.json                 Claude Code   {"mcpServers": {...}}
    .agents/mcp_config.json   Antigravity   {"mcpServers": {...}}
    .gemini/settings.json     Gemini CLI    {"context": {"fileName": ["AGENTS.md"]}, "mcpServers": {...}}
    .codex/config.toml        Codex         una tabla [mcp_servers.<nombre>] por servidor

Cada servidor se lanza con command = el Python actual (con `poetry run`, el del .venv) y args = [ruta absoluta].
En los JSON se conservan las demás claves y servidores que ya hubiera; los servidores de la lista cuyo archivo
ya no existe se quitan. `.codex/config.toml` se genera completo. Es seguro ejecutarlo varias veces.
Solo corre dentro del entorno de Poetry (.venv del proyecto).
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parents[1]
VENV_POETRY = RAIZ / ".venv"  # poetry.toml: virtualenvs.in-project = true
COMANDO = "poetry run python scripts/configurar_mcp.py"

SERVIDORES = {
    "presupuesto-archivos": "mcp_servers/fs_server.py",
    "presupuesto-db": "mcp_servers/db_server.py",
    "presupuesto-contexto": "mcp_servers/rag_server.py",
}
CLAUDE_CODE = Path(".mcp.json")
ANTIGRAVITY = Path(".agents/mcp_config.json")
GEMINI = Path(".gemini/settings.json")
CODEX = Path(".codex/config.toml")


def en_entorno_poetry() -> bool:
    """True si el intérprete actual es el del .venv de Poetry de este proyecto."""
    return os.path.normcase(Path(sys.prefix).resolve()) == os.path.normcase(VENV_POETRY.resolve())


def servidores_existentes(raiz: Path, python: str) -> dict[str, dict[str, Any]]:
    """{nombre: {"command": python, "args": [ruta absoluta]}} solo para los archivos que existen."""
    return {
        nombre: {"command": python, "args": [str((raiz / relativa).resolve())]}
        for nombre, relativa in SERVIDORES.items()
        if (raiz / relativa).is_file()
    }


def _leer_json(ruta: Path) -> dict[str, Any]:
    if not ruta.is_file():
        return {}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{ruta} no es JSON válido ({error}); corrígelo o bórralo y vuelve a ejecutar") from None
    return datos if isinstance(datos, dict) else {}


def _escribir_json(ruta: Path, datos: dict[str, Any]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _con_servidores(datos: dict[str, Any], servidores: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Pone nuestros servidores en datos["mcpServers"], conservando los ajenos y quitando los nuestros que ya no existen."""
    actuales = datos.get("mcpServers") if isinstance(datos.get("mcpServers"), dict) else {}
    ajenos = {nombre: valor for nombre, valor in actuales.items() if nombre not in SERVIDORES}
    return {**datos, "mcpServers": {**ajenos, **servidores}}


def _toml_texto(valor: str) -> str:
    # Una cadena JSON (comillas dobles, \\ y \" escapados, ensure_ascii) es también una cadena básica TOML válida.
    return json.dumps(valor)


def toml_codex(servidores: dict[str, dict[str, Any]]) -> str:
    lineas = [f"# Generado por {COMANDO}: no lo edites a mano, vuelve a ejecutar el script.", ""]
    for nombre, servidor in servidores.items():
        lineas += [
            f"[mcp_servers.{_toml_texto(nombre)}]",
            f"command = {_toml_texto(servidor['command'])}",
            f"args = [{', '.join(_toml_texto(a) for a in servidor['args'])}]",
            "startup_timeout_sec = 30",
            "",
        ]
    return "\n".join(lineas)


def configurar(raiz: Path, python: str) -> tuple[list[str], list[Path]]:
    """Escribe los 4 archivos bajo `raiz`. Devuelve (nombres de servidores configurados, archivos escritos)."""
    servidores = servidores_existentes(raiz, python)

    for relativa in (CLAUDE_CODE, ANTIGRAVITY):
        ruta = raiz / relativa
        _escribir_json(ruta, _con_servidores(_leer_json(ruta), servidores))

    gemini = _con_servidores(_leer_json(raiz / GEMINI), servidores)
    contexto = gemini.get("context") if isinstance(gemini.get("context"), dict) else {}
    gemini["context"] = {**contexto, "fileName": ["AGENTS.md"]}
    _escribir_json(raiz / GEMINI, gemini)

    (raiz / CODEX).parent.mkdir(parents=True, exist_ok=True)
    (raiz / CODEX).write_text(toml_codex(servidores), encoding="utf-8")

    return list(servidores), [raiz / r for r in (CLAUDE_CODE, ANTIGRAVITY, GEMINI, CODEX)]


def main() -> int:
    if not en_entorno_poetry():
        print(
            f"Este script debe ejecutarse con Poetry (intérprete actual: {sys.executable}).\n"
            f"Usa: {COMANDO}   (si es la primera vez: poetry install)",
            file=sys.stderr,
        )
        return 1
    for flujo in (sys.stdout, sys.stderr):  # la consola de Windows puede no ser UTF-8 (✅, tildes)
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")

    try:
        nombres, archivos = configurar(RAIZ, sys.executable)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    if not nombres:
        print(f"⚠️  No existe ninguno de los servidores: {', '.join(SERVIDORES.values())}", file=sys.stderr)
    print(f"✅ Configuración escrita para: {', '.join(nombres) or '(ninguno)'}")
    for archivo in archivos:
        print(f"   {archivo.relative_to(RAIZ).as_posix()}")
    print(f"Python: {sys.executable}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
