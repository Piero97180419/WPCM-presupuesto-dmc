"""Pruebas del servidor MCP "presupuesto-contexto" (mcp_servers/rag_server.py).

- La herramienta buscar_codigo por el protocolo MCP, con buscar() reemplazada (rápido y sin índice real).
- Por stdio, como lo lanza un cliente real: stdout solo lleva protocolo (nada de print()).
"""

import ast
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from mcp_servers import rag_server

SERVIDOR = Path(rag_server.__file__)
REPO = SERVIDOR.parents[1]
RESULTADO = {"ruta": "app/x.py", "nombre": "f", "tipo": "python", "inicio": 1, "fin": 2, "distancia": 0.3,
             "fragmento": "# app/x.py · f\ndef f(): ..."}


@pytest.fixture
def pedidos(monkeypatch):
    """Reemplaza buscar(): guarda (consulta, n) de cada llamada y devuelve n resultados."""
    llamadas = []

    def buscar_falso(consulta, n):
        llamadas.append((consulta, n))
        return [RESULTADO] * n

    monkeypatch.setattr(rag_server, "buscar", buscar_falso)
    return llamadas


async def _llamar(**argumentos):
    async with Client(rag_server.servidor) as cliente:
        return await cliente.call_tool("buscar_codigo", argumentos)


def _texto(resultado) -> str:
    return "".join(bloque.text for bloque in resultado.content)


@pytest.mark.anyio
async def test_expone_solo_buscar_codigo():
    async with Client(rag_server.servidor) as cliente:
        assert cliente.server_info.name == "presupuesto-contexto"
        herramientas = (await cliente.list_tools()).tools
    assert [h.name for h in herramientas] == ["buscar_codigo"]
    assert herramientas[0].input_schema["required"] == ["consulta"]
    assert "por significado" in herramientas[0].description


@pytest.mark.anyio
async def test_devuelve_los_resultados_de_buscar(pedidos):
    resultado = await _llamar(consulta="validación presupuesto")
    assert not resultado.is_error
    assert resultado.structured_content["result"] == [RESULTADO] * 4
    assert pedidos == [("validación presupuesto", 4)]  # cantidad por defecto


@pytest.mark.anyio
@pytest.mark.parametrize(("cantidad", "usada"), [(1, 1), (8, 8), (9, 8), (100, 8), (0, 1), (-5, 1)])
async def test_limita_la_cantidad_entre_1_y_8(pedidos, cantidad, usada):
    await _llamar(consulta="x", cantidad=cantidad)
    assert pedidos == [("x", usada)]


@pytest.mark.anyio
async def test_sin_indice_devuelve_tool_error(monkeypatch):
    def sin_indice(consulta, n):
        raise RuntimeError("No hay índice. Ejecuta: poetry run python rag/indexar.py")

    monkeypatch.setattr(rag_server, "buscar", sin_indice)
    resultado = await _llamar(consulta="x")
    assert resultado.is_error
    assert "No hay índice. Ejecuta: poetry run python rag/indexar.py" in _texto(resultado)


def test_el_servidor_no_usa_print():
    arbol = ast.parse(SERVIDOR.read_text(encoding="utf-8"))
    llamadas = [n.func.id for n in ast.walk(arbol) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "print" not in llamadas


@pytest.mark.anyio
async def test_arranca_por_stdio_como_lo_lanza_un_cliente():
    """Proceso aparte, lanzado por ruta (no como paquete): debe poder importar rag/ y hablar solo protocolo."""
    parametros = StdioServerParameters(command=sys.executable, args=[str(SERVIDOR)], cwd=str(REPO.parent))
    async with Client(parametros, read_timeout_seconds=60) as cliente:
        herramientas = (await cliente.list_tools()).tools
    assert [h.name for h in herramientas] == ["buscar_codigo"]
