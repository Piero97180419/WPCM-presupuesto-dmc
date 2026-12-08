"""Indexa el código y la documentación del repo en Chroma, para búsquedas semánticas (RAG).

Uso:
    poetry run python rag/indexar.py      (requiere el grupo opcional: poetry install --with rag)

- Base: chromadb.PersistentClient en .chroma/ de la raíz (en .gitignore). Colección "codigo", métrica coseno.
- Embeddings: modelo multilingüe de rag/embeddings.py (paraphrase-multilingual-MiniLM-L12-v2, con fastembed).
- Recorre la raíz e ignora IGNORADOS. Fragmenta:
    .py  con ast: un fragmento por función o clase de primer nivel (con sus decoradores);
         si el archivo no tiene ninguna, el archivo completo.
    .md  un fragmento por sección (encabezados #, ## y ###); el texto antes del primero también cuenta.
- Metadatos: ruta (relativa, con /), nombre, tipo (python | markdown), inicio y fin (líneas, desde 1).
  id = "<ruta>:<inicio>". El texto indexado empieza con "# <ruta> · <nombre>".
- Reindexado completo: borra la colección si existe y la vuelve a crear.
Solo corre dentro del entorno de Poetry (.venv del proyecto).
"""

import ast
import os
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
VENV_POETRY = RAIZ / ".venv"  # poetry.toml: virtualenvs.in-project = true
COMANDO = "poetry run python rag/indexar.py"
CARPETA_CHROMA = RAIZ / ".chroma"
COLECCION = "codigo"
IGNORADOS = {".venv", ".git", "data", ".chroma", "logs", "__pycache__", ".pytest_cache", ".ruff_cache",
             ".claude"}  # .claude: configuración local y la skill de terceros ui-ux-pro-max, no es del proyecto

_ENCABEZADO = re.compile(r"^(#{1,3})\s+(.+?)\s*#*\s*$")  # "#", "##" o "###"; "####" queda dentro de la sección
_CERCA = re.compile(r"^\s*(```|~~~)")  # bloque de código: sus "#" no son encabezados


@dataclass(frozen=True)
class Fragmento:
    ruta: str  # relativa a la raíz, con "/"
    nombre: str
    tipo: str  # "python" | "markdown"
    inicio: int  # línea inicial, desde 1
    fin: int  # línea final, incluida
    cuerpo: str

    @property
    def id(self) -> str:
        return f"{self.ruta}:{self.inicio}"

    @property
    def texto(self) -> str:
        return f"# {self.ruta} · {self.nombre}\n{self.cuerpo}"

    @property
    def metadatos(self) -> dict[str, str | int]:
        return {"ruta": self.ruta, "nombre": self.nombre, "tipo": self.tipo, "inicio": self.inicio, "fin": self.fin}


def en_entorno_poetry() -> bool:
    """True si el intérprete actual es el del .venv de Poetry de este proyecto."""
    return os.path.normcase(Path(sys.prefix).resolve()) == os.path.normcase(VENV_POETRY.resolve())


# --- Fragmentación (no necesita chromadb) ------------------------------------------------------


def fragmentos_python(ruta: str, texto: str) -> list[Fragmento]:
    """Un fragmento por función o clase de primer nivel, desde su primer decorador; si no hay, el archivo completo."""
    lineas = texto.splitlines()
    try:
        arbol = ast.parse(texto)
    except SyntaxError:
        arbol = None  # se indexa completo: sigue siendo útil para buscar
    definiciones = [
        nodo for nodo in (arbol.body if arbol else [])
        if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    ]
    if not definiciones:
        return [Fragmento(ruta, Path(ruta).name, "python", 1, len(lineas), texto)] if texto.strip() else []
    fragmentos = []
    for nodo in definiciones:
        inicio = min([nodo.lineno, *(decorador.lineno for decorador in nodo.decorator_list)])
        fin = nodo.end_lineno or nodo.lineno
        fragmentos.append(Fragmento(ruta, nodo.name, "python", inicio, fin, "\n".join(lineas[inicio - 1:fin])))
    return fragmentos


def fragmentos_markdown(ruta: str, texto: str) -> list[Fragmento]:
    """Un fragmento por sección #, ## o ###. Ignora los "#" dentro de bloques de código."""
    lineas = texto.splitlines()
    cortes: list[tuple[int, str]] = []  # (índice de línea, nombre de la sección)
    en_codigo = False
    for indice, linea in enumerate(lineas):
        if _CERCA.match(linea):
            en_codigo = not en_codigo
        elif not en_codigo and (encabezado := _ENCABEZADO.match(linea)):
            cortes.append((indice, encabezado.group(2)))
    if not cortes or cortes[0][0] > 0:
        cortes.insert(0, (0, Path(ruta).name))  # texto antes del primer encabezado
    fragmentos = []
    for numero, (inicio, nombre) in enumerate(cortes):
        fin = cortes[numero + 1][0] if numero + 1 < len(cortes) else len(lineas)
        bloque = lineas[inicio:fin]
        while bloque and not bloque[-1].strip():  # sin las líneas en blanco antes de la sección siguiente
            bloque.pop()
        if any(linea.strip() for linea in bloque):
            fragmentos.append(Fragmento(ruta, nombre, "markdown", inicio + 1, inicio + len(bloque), "\n".join(bloque)))
    return fragmentos


def archivos(raiz: Path) -> Iterator[Path]:
    """Los .py y .md de la raíz, sin entrar a IGNORADOS, en orden estable."""
    for carpeta, subcarpetas, nombres in os.walk(raiz):
        subcarpetas[:] = sorted(nombre for nombre in subcarpetas if nombre not in IGNORADOS)
        for nombre in sorted(nombres):
            if nombre.endswith((".py", ".md")):
                yield Path(carpeta) / nombre


def fragmentar(raiz: Path) -> list[Fragmento]:
    fragmentos = []
    for archivo in archivos(raiz):
        ruta = archivo.relative_to(raiz).as_posix()
        try:
            texto = archivo.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            print(f"⚠️  Se omite {ruta}: no es texto UTF-8", file=sys.stderr)
            continue
        separar = fragmentos_python if archivo.suffix == ".py" else fragmentos_markdown
        fragmentos.extend(separar(ruta, texto))
    return fragmentos


# --- Indexado en Chroma ----------------------------------------------------------------------


def indexar(raiz: Path = RAIZ, carpeta: Path = CARPETA_CHROMA) -> int:
    """Borra y recrea la colección con todos los fragmentos. Devuelve cuántos indexó."""
    import chromadb
    from chromadb.config import Settings
    from chromadb.errors import NotFoundError

    if __package__:
        from rag.embeddings import EmbeddingMultilingue
    else:  # ejecutado como script: rag/ está en sys.path
        from embeddings import EmbeddingMultilingue

    fragmentos = fragmentar(raiz)
    # Sin telemetría: indexar el repo no envía nada fuera de la máquina.
    cliente = chromadb.PersistentClient(path=str(carpeta), settings=Settings(anonymized_telemetry=False))
    try:
        cliente.delete_collection(COLECCION)
    except (NotFoundError, ValueError):
        pass  # no existía
    coleccion = cliente.create_collection(
        COLECCION, embedding_function=EmbeddingMultilingue(), configuration={"hnsw": {"space": "cosine"}}
    )
    lote = cliente.get_max_batch_size()
    for desde in range(0, len(fragmentos), lote):
        parte = fragmentos[desde:desde + lote]
        coleccion.add(
            ids=[f.id for f in parte], documents=[f.texto for f in parte], metadatas=[f.metadatos for f in parte]
        )
    return len(fragmentos)


def main() -> int:
    if not en_entorno_poetry():
        print(
            f"Este script debe ejecutarse con Poetry (intérprete actual: {sys.executable}).\n"
            f"Usa: {COMANDO}   (si es la primera vez: poetry install --with rag)",
            file=sys.stderr,
        )
        return 1
    if hasattr(sys.stderr, "reconfigure"):  # la consola de Windows puede no ser UTF-8 (✅, tildes)
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        import chromadb  # noqa: F401
    except ImportError:
        print("Falta chromadb (grupo opcional 'rag'). Instálalo con: poetry install --with rag", file=sys.stderr)
        return 1
    total = indexar()
    print(f"✅ {total} fragmentos indexados en .chroma/ (colección '{COLECCION}')", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
