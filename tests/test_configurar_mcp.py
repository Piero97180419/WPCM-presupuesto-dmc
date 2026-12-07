"""Pruebas de scripts/configurar_mcp.py. Todas escriben en tmp_path: nunca tocan la configuración real."""

import json
import tomllib
from pathlib import Path

import pytest

from scripts import configurar_mcp

PYTHON = r"C:\proyecto\.venv\Scripts\python.exe"  # con barras invertidas: deben quedar bien escapadas


@pytest.fixture
def raiz(tmp_path) -> Path:
    (tmp_path / "mcp_servers").mkdir()
    (tmp_path / "mcp_servers" / "fs_server.py").write_text("", encoding="utf-8")
    return tmp_path


def _json(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8"))


def test_solo_configura_los_servidores_que_existen(raiz):
    nombres, archivos = configurar_mcp.configurar(raiz, PYTHON)
    assert nombres == ["presupuesto-archivos"]
    assert [a.relative_to(raiz).as_posix() for a in archivos] == [
        ".mcp.json", ".agents/mcp_config.json", ".gemini/settings.json", ".codex/config.toml",
    ]
    esperado = {"presupuesto-archivos": {"command": PYTHON, "args": [str((raiz / "mcp_servers/fs_server.py").resolve())]}}
    assert _json(raiz / ".mcp.json") == {"mcpServers": esperado}
    assert _json(raiz / ".agents/mcp_config.json") == {"mcpServers": esperado}
    assert _json(raiz / ".gemini/settings.json") == {"context": {"fileName": ["AGENTS.md"]}, "mcpServers": esperado}


def test_codex_es_toml_valido_con_rutas_de_windows(raiz):
    (raiz / "mcp_servers" / "db_server.py").write_text("", encoding="utf-8")
    configurar_mcp.configurar(raiz, PYTHON)
    codex = tomllib.loads((raiz / ".codex/config.toml").read_text(encoding="utf-8"))
    assert set(codex["mcp_servers"]) == {"presupuesto-archivos", "presupuesto-db"}
    db = codex["mcp_servers"]["presupuesto-db"]
    assert db == {
        "command": PYTHON,
        "args": [str((raiz / "mcp_servers/db_server.py").resolve())],
        "startup_timeout_sec": 30,
    }


def test_conserva_lo_ajeno_y_quita_los_servidores_propios_que_ya_no_existen(raiz):
    previo = {
        "otraClave": 1,
        "mcpServers": {"ajeno": {"command": "x"}, "presupuesto-db": {"command": "viejo"}},
        "context": {"fileName": ["OTRO.md"], "otro": True},
    }
    for relativa in (".mcp.json", ".gemini/settings.json"):
        (raiz / relativa).parent.mkdir(parents=True, exist_ok=True)
        (raiz / relativa).write_text(json.dumps(previo), encoding="utf-8")

    configurar_mcp.configurar(raiz, PYTHON)
    claude = _json(raiz / ".mcp.json")
    assert claude["otraClave"] == 1
    assert set(claude["mcpServers"]) == {"ajeno", "presupuesto-archivos"}  # presupuesto-db ya no existe: se quita
    gemini = _json(raiz / ".gemini/settings.json")
    assert gemini["context"] == {"fileName": ["AGENTS.md"], "otro": True}


def test_es_seguro_ejecutarlo_dos_veces(raiz):
    configurar_mcp.configurar(raiz, PYTHON)
    antes = {p: p.read_text(encoding="utf-8") for p in raiz.rglob("*") if p.is_file()}
    configurar_mcp.configurar(raiz, PYTHON)
    assert antes == {p: p.read_text(encoding="utf-8") for p in raiz.rglob("*") if p.is_file()}


def test_un_json_roto_da_un_error_claro(raiz):
    (raiz / ".mcp.json").write_text("{roto", encoding="utf-8")
    with pytest.raises(ValueError, match="no es JSON válido"):
        configurar_mcp.configurar(raiz, PYTHON)


def test_los_archivos_generados_estan_en_gitignore():
    ignorados = (configurar_mcp.RAIZ / ".gitignore").read_text(encoding="utf-8").splitlines()
    for linea in (".mcp.json", ".gemini/", ".codex/", ".agents/mcp_config.json"):
        assert linea in ignorados
