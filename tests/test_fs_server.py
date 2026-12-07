"""Pruebas del servidor MCP "presupuesto-archivos" (mcp_servers/fs_server.py).

- `_ruta_segura`: no se sale del proyecto ni se entra a lo protegido (con `..`, rutas absolutas, mayúsculas, enlaces).
- Herramientas por el protocolo MCP con el cliente en memoria del SDK 2.x, sobre una raíz temporal.
- Por stdio, como lo lanza un cliente real: stdout solo lleva protocolo (nada de print()).
"""

import ast
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters
from mcp.server.mcpserver.exceptions import ToolError

from mcp_servers import fs_server

SERVIDOR = Path(fs_server.__file__)
REPO = SERVIDOR.parents[1]


@pytest.fixture
def raiz(tmp_path, monkeypatch):
    """Un proyecto de juguete con archivos normales y todo lo protegido."""
    proyecto = tmp_path / "proyecto"
    (proyecto / "app").mkdir(parents=True)
    (proyecto / "app" / "main.py").write_text("print('hola')\n", encoding="utf-8")
    (proyecto / "AGENTS.md").write_text("# Reglas ñandú\n", encoding="utf-8")
    (proyecto / "grande.txt").write_text("x" * (fs_server.TAMANO_MAXIMO + 1), encoding="utf-8")
    (proyecto / "justo.txt").write_text("x" * fs_server.TAMANO_MAXIMO, encoding="utf-8")
    (proyecto / "imagen.bin").write_bytes(b"\xff\xfe\x00\x81")
    (proyecto / ".env").write_text("SECRETO=1\n", encoding="utf-8")
    for carpeta in (".git", ".venv", "data", ".chroma", "logs", "app/__pycache__"):
        (proyecto / carpeta).mkdir(parents=True)
        (proyecto / carpeta / "x.txt").write_text("protegido\n", encoding="utf-8")
    (tmp_path / "fuera.txt").write_text("fuera del proyecto\n", encoding="utf-8")
    monkeypatch.setattr(fs_server, "RAIZ", proyecto.resolve())
    return proyecto


async def _llamar(herramienta: str, **argumentos):
    async with Client(fs_server.servidor) as cliente:
        return await cliente.call_tool(herramienta, argumentos)


def _texto(resultado) -> str:
    return "".join(bloque.text for bloque in resultado.content)


# --- _ruta_segura ------------------------------------------------------------------------


@pytest.mark.parametrize("ruta", ["AGENTS.md", "app/main.py", "./app/../AGENTS.md", "app", "."])
def test_ruta_segura_acepta_rutas_del_proyecto(raiz, ruta):
    assert fs_server._ruta_segura(ruta).is_relative_to(raiz.resolve())


@pytest.mark.parametrize("ruta", ["../fuera.txt", "app/../../fuera.txt", "..", "{fuera}"])
def test_ruta_segura_rechaza_lo_que_sale_del_proyecto(raiz, ruta):
    ruta = ruta.format(fuera=raiz.parent / "fuera.txt")  # una ruta absoluta de afuera
    with pytest.raises(ToolError, match=r"^Acceso denegado: '.*' está fuera del proyecto$"):
        fs_server._ruta_segura(ruta)


@pytest.mark.parametrize(
    "ruta",
    [".env", ".git/x.txt", ".venv", "data/x.txt", ".chroma/x.txt", "logs", "app/__pycache__/x.txt",
     "app/../data/x.txt", "DATA/x.txt", ".ENV", ".Git"],
)
def test_ruta_segura_rechaza_lo_protegido(raiz, ruta):
    with pytest.raises(ToolError, match=r"^Acceso denegado: '.*' es una carpeta o archivo protegido$"):
        fs_server._ruta_segura(ruta)


def test_un_enlace_que_apunta_afuera_no_sirve_para_salir(raiz):
    try:
        (raiz / "atajo").symlink_to(raiz.parent, target_is_directory=True)
    except OSError:
        pytest.skip("este sistema no permite crear enlaces simbólicos sin permisos")
    with pytest.raises(ToolError, match="está fuera del proyecto"):
        fs_server._ruta_segura("atajo/fuera.txt")


def test_un_enlace_hacia_lo_protegido_tambien_se_rechaza(raiz):
    try:
        (raiz / "secreto").symlink_to(raiz / ".env")
    except OSError:
        pytest.skip("este sistema no permite crear enlaces simbólicos sin permisos")
    with pytest.raises(ToolError, match="protegido"):
        fs_server._ruta_segura("secreto")


# --- Herramientas por el protocolo MCP -----------------------------------------------------


@pytest.mark.anyio
async def test_expone_las_dos_herramientas_con_su_descripcion():
    async with Client(fs_server.servidor) as cliente:
        assert cliente.server_info.name == "presupuesto-archivos"
        herramientas = {h.name: h for h in (await cliente.list_tools()).tools}
    assert set(herramientas) == {"listar_archivos", "leer_archivo"}
    assert "carpetas terminan en \"/\"" in herramientas["listar_archivos"].description
    assert "100 000 bytes" in herramientas["leer_archivo"].description
    assert herramientas["leer_archivo"].input_schema["required"] == ["ruta"]


@pytest.mark.anyio
async def test_listar_ordena_marca_carpetas_y_oculta_lo_protegido(raiz):
    resultado = await _llamar("listar_archivos")
    assert not resultado.is_error
    assert resultado.structured_content["result"] == ["AGENTS.md", "app/", "grande.txt", "imagen.bin", "justo.txt"]

    resultado = await _llamar("listar_archivos", carpeta="app")
    assert resultado.structured_content["result"] == ["main.py"]  # sin __pycache__/


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("carpeta", "mensaje"),
    [
        ("data", "Acceso denegado: 'data' es una carpeta o archivo protegido"),
        ("..", "Acceso denegado: '..' está fuera del proyecto"),
        ("no_existe", "No existe la carpeta 'no_existe'"),
        ("AGENTS.md", "'AGENTS.md' no es una carpeta"),
    ],
)
async def test_listar_da_error_claro(raiz, carpeta, mensaje):
    resultado = await _llamar("listar_archivos", carpeta=carpeta)
    assert resultado.is_error
    assert mensaje in _texto(resultado)


@pytest.mark.anyio
async def test_leer_devuelve_el_texto_utf8(raiz):
    resultado = await _llamar("leer_archivo", ruta="AGENTS.md")
    assert not resultado.is_error
    assert _texto(resultado) == "# Reglas ñandú\n"
    assert not (await _llamar("leer_archivo", ruta="justo.txt")).is_error  # exactamente el máximo: se permite


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("ruta", "mensaje"),
    [
        (".env", "Acceso denegado: '.env' es una carpeta o archivo protegido"),
        ("data/x.txt", "Acceso denegado: 'data/x.txt' es una carpeta o archivo protegido"),
        ("../fuera.txt", "Acceso denegado: '../fuera.txt' está fuera del proyecto"),
        ("no_existe.md", "No existe el archivo 'no_existe.md'"),
        ("app", "'app' no es un archivo"),
        ("grande.txt", f"'grande.txt' es demasiado grande: {fs_server.TAMANO_MAXIMO + 1} bytes"),
        ("imagen.bin", "'imagen.bin' no es un archivo de texto UTF-8"),
    ],
)
async def test_leer_da_error_claro(raiz, ruta, mensaje):
    resultado = await _llamar("leer_archivo", ruta=ruta)
    assert resultado.is_error
    assert mensaje in _texto(resultado)
    assert "SECRETO" not in _texto(resultado) and "protegido\n" not in _texto(resultado)


# --- stdout es el canal del protocolo ----------------------------------------------------


def test_el_servidor_no_usa_print():
    arbol = ast.parse(SERVIDOR.read_text(encoding="utf-8"))
    llamadas = [n.func.id for n in ast.walk(arbol) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "print" not in llamadas


@pytest.mark.anyio
async def test_funciona_por_stdio_como_lo_lanza_un_cliente(tmp_path):
    """Lanza el servidor como proceso aparte: si algo escribiera en stdout, el protocolo se rompería."""
    (tmp_path / "hola.txt").write_text("hola\n", encoding="utf-8")
    parametros = StdioServerParameters(
        command=sys.executable, args=[str(SERVIDOR)], env={"FS_RAIZ": str(tmp_path)}, cwd=str(REPO)
    )
    async with Client(parametros, read_timeout_seconds=30) as cliente:
        listado = await cliente.call_tool("listar_archivos", {})
        leido = await cliente.call_tool("leer_archivo", {"ruta": "hola.txt"})
    assert listado.structured_content["result"] == ["hola.txt"]
    assert _texto(leido) == "hola\n"
