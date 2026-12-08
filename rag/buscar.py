"""Búsqueda por significado en el índice del repo (colección "codigo" de .chroma/, creada por rag/indexar.py).

Uso:
    poetry run python rag/buscar.py <pregunta>      (requiere el grupo opcional: poetry install --with rag)

Imprime una línea por resultado: distancia, ruta:inicio-fin y (nombre). Distancia coseno: 0 = idéntico, menor
es más parecido. Desde código: `buscar(consulta, n)` devuelve una lista de dict.
Solo corre dentro del entorno de Poetry (.venv del proyecto).
"""

import sys
from pathlib import Path
from typing import Any

if __package__:
    from rag.indexar import CARPETA_CHROMA, COLECCION, en_entorno_poetry
else:  # ejecutado como script: rag/ está en sys.path
    from indexar import CARPETA_CHROMA, COLECCION, en_entorno_poetry

COMANDO = "poetry run python rag/buscar.py <pregunta>"
SIN_INDICE = "No hay índice. Ejecuta: poetry run python rag/indexar.py"


def buscar(consulta: str, n: int = 3, carpeta: Path = CARPETA_CHROMA) -> list[dict[str, Any]]:
    """Los `n` fragmentos más parecidos a `consulta`, del más al menos parecido.

    Cada resultado: ruta, nombre, tipo, inicio, fin, "distancia" (coseno, 3 decimales) y "fragmento" (el texto).
    RuntimeError si no hay índice.
    """
    import chromadb
    from chromadb.config import Settings
    from chromadb.errors import NotFoundError

    if __package__:
        from rag.embeddings import EmbeddingMultilingue
    else:  # ejecutado como script: rag/ está en sys.path
        from embeddings import EmbeddingMultilingue

    if not carpeta.is_dir():  # PersistentClient crearía la carpeta vacía
        raise RuntimeError(SIN_INDICE)
    cliente = chromadb.PersistentClient(path=str(carpeta), settings=Settings(anonymized_telemetry=False))
    try:
        coleccion = cliente.get_collection(COLECCION, embedding_function=EmbeddingMultilingue())
    except (NotFoundError, ValueError):
        raise RuntimeError(SIN_INDICE) from None
    respuesta = coleccion.query(
        query_texts=[consulta], n_results=n, include=["metadatas", "distances", "documents"]
    )
    return [
        {**metadatos, "distancia": round(distancia, 3), "fragmento": documento}
        for metadatos, distancia, documento in zip(
            respuesta["metadatas"][0], respuesta["distances"][0], respuesta["documents"][0], strict=True
        )
    ]


def linea(resultado: dict[str, Any]) -> str:
    r = resultado
    return f"{r['distancia']:.3f}  {r['ruta']}:{r['inicio']}-{r['fin']}  ({r['nombre']})"


def main(argumentos: list[str]) -> int:
    if not en_entorno_poetry():
        print(
            f"Este script debe ejecutarse con Poetry (intérprete actual: {sys.executable}).\n"
            f"Usa: {COMANDO}   (si es la primera vez: poetry install --with rag)",
            file=sys.stderr,
        )
        return 1
    for flujo in (sys.stdout, sys.stderr):  # la consola de Windows puede no ser UTF-8 (tildes)
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    consulta = " ".join(argumentos).strip()
    if not consulta:
        print(f"Falta la pregunta. Usa: {COMANDO}", file=sys.stderr)
        return 2
    try:
        resultados = buscar(consulta)
    except ImportError:
        print("Falta chromadb (grupo opcional 'rag'). Instálalo con: poetry install --with rag", file=sys.stderr)
        return 1
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1
    for resultado in resultados:
        print(linea(resultado))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
