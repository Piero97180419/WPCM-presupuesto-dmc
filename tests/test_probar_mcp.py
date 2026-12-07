"""Pruebas de scripts/probar_mcp.py (cliente MCP de prueba) contra mcp_servers/fs_server.py por stdio."""

import sys

import pytest
from mcp import StdioServerParameters

from scripts import probar_mcp

SERVIDOR = str(probar_mcp.RAIZ / "mcp_servers" / "fs_server.py")


@pytest.mark.parametrize(
    ("pares", "esperado"),
    [
        (["ruta=AGENTS.md"], {"ruta": "AGENTS.md"}),
        (["n=3", "x=2.5", "si=true"], {"n": 3, "x": 2.5, "si": True}),
        (["lista=[1, 2]"], {"lista": [1, 2]}),
        (["ruta=a=b.txt"], {"ruta": "a=b.txt"}),  # corta en el primer "="
        (["texto="], {"texto": ""}),
        (["ruta=../../secreto.txt"], {"ruta": "../../secreto.txt"}),
    ],
)
def test_interpreta_clave_valor_como_json_o_texto(pares, esperado):
    assert probar_mcp.interpretar_argumentos(pares) == esperado


@pytest.mark.parametrize("par", ["sin_igual", "=valor"])
def test_rechaza_argumentos_sin_clave_o_sin_igual(par):
    with pytest.raises(ValueError, match="usa clave=valor"):
        probar_mcp.interpretar_argumentos([par])


def test_una_url_se_usa_tal_cual_y_un_py_se_lanza_con_el_mismo_python():
    assert probar_mcp.destino("http://127.0.0.1:8765/mcp") == "http://127.0.0.1:8765/mcp"
    parametros = probar_mcp.destino(SERVIDOR)
    assert isinstance(parametros, StdioServerParameters)
    assert parametros.command == sys.executable
    with pytest.raises(FileNotFoundError):
        probar_mcp.destino("no_existe.py")


def test_lista_las_herramientas(capsys):
    assert probar_mcp.main([SERVIDOR]) == 0
    assert capsys.readouterr().out == "Herramientas: ['listar_archivos', 'leer_archivo']\n"


def test_llama_a_una_herramienta_e_imprime_error_y_bloques(capsys):
    assert probar_mcp.main([SERVIDOR, "leer_archivo", "ruta=AGENTS.md"]) == 0
    salida = capsys.readouterr().out
    assert "¿Error?: False\n# AGENTS.md — Presupuesto-DMC" in salida


@pytest.mark.parametrize(
    ("ruta", "mensaje"),
    [("../../secreto.txt", "está fuera del proyecto"), (".env", "es una carpeta o archivo protegido")],
)
def test_muestra_el_acceso_denegado_del_servidor(capsys, ruta, mensaje):
    assert probar_mcp.main([SERVIDOR, "leer_archivo", f"ruta={ruta}"]) == 0
    salida = capsys.readouterr().out
    assert "¿Error?: True" in salida
    assert f"Acceso denegado: '{ruta}' {mensaje}" in salida


def test_sin_argumentos_muestra_el_uso(capsys):
    assert probar_mcp.main([]) == 2
    assert "Uso:" in capsys.readouterr().out
