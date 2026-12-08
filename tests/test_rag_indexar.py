"""Pruebas de rag/indexar.py.

- Fragmentación de .py y .md y recorrido de carpetas: no necesitan chromadb.
- Indexado en Chroma: solo si está el grupo opcional "rag" (poetry install --with rag); si no, se salta.
"""

import pytest

from rag import indexar


def _requiere_rag() -> None:
    """Salta la prueba si falta el grupo opcional "rag" (poetry install --with rag)."""
    pytest.importorskip("chromadb", reason="grupo opcional 'rag' no instalado")
    pytest.importorskip("fastembed", reason="grupo opcional 'rag' no instalado")

PY = '''"""Módulo."""
import os

CONSTANTE = 1


@decorador
@otro(1)
def uno():
    return 1


class Dos:
    def metodo(self):
        pass


async def tres():
    pass
'''

MD = """Texto antes del primer encabezado.

# Título

Intro.

## Sección A

Texto A.
#### Subsubsección (queda dentro de A)

```bash
# esto es un comentario, no un encabezado
```

### Sección B ###
Texto B.


"""


def test_python_un_fragmento_por_funcion_o_clase_con_decoradores():
    fragmentos = indexar.fragmentos_python("app/x.py", PY)
    assert [(f.nombre, f.inicio, f.fin) for f in fragmentos] == [("uno", 7, 10), ("Dos", 13, 15), ("tres", 18, 19)]
    uno = fragmentos[0]
    assert uno.cuerpo.startswith("@decorador\n@otro(1)\ndef uno():")
    assert uno.id == "app/x.py:7"
    assert uno.texto.startswith("# app/x.py · uno\n@decorador")
    assert uno.metadatos == {"ruta": "app/x.py", "nombre": "uno", "tipo": "python", "inicio": 7, "fin": 10}
    assert "metodo" not in [f.nombre for f in fragmentos]  # solo primer nivel


def test_python_sin_funciones_ni_clases_se_indexa_completo():
    texto = "A = 1\nB = 2\n"
    (fragmento,) = indexar.fragmentos_python("app/config.py", texto)
    assert (fragmento.nombre, fragmento.inicio, fragmento.fin, fragmento.cuerpo) == ("config.py", 1, 2, texto)


@pytest.mark.parametrize("texto", ["", "\n\n"])
def test_python_vacio_no_genera_fragmentos(texto):
    assert indexar.fragmentos_python("app/__init__.py", texto) == []


def test_python_con_error_de_sintaxis_se_indexa_completo():
    (fragmento,) = indexar.fragmentos_python("roto.py", "def (:\n")
    assert fragmento.nombre == "roto.py"


def test_markdown_un_fragmento_por_seccion_hasta_tres_niveles():
    fragmentos = indexar.fragmentos_markdown("docs/x.md", MD)
    assert [(f.nombre, f.inicio, f.fin) for f in fragmentos] == [
        ("x.md", 1, 1), ("Título", 3, 5), ("Sección A", 7, 14), ("Sección B", 16, 17),
    ]
    seccion_a = fragmentos[2]
    assert "#### Subsubsección" in seccion_a.cuerpo and "# esto es un comentario" in seccion_a.cuerpo
    assert seccion_a.tipo == "markdown" and seccion_a.id == "docs/x.md:7"
    assert seccion_a.texto.startswith("# docs/x.md · Sección A\n## Sección A")


def test_los_ids_son_unicos_en_el_repo():
    fragmentos = indexar.fragmentar(indexar.RAIZ)
    ids = [f.id for f in fragmentos]
    assert len(ids) == len(set(ids)) > 0


def test_recorrido_ignora_las_carpetas_excluidas(tmp_path):
    for carpeta in [*indexar.IGNORADOS, "app", "app/__pycache__"]:
        (tmp_path / carpeta).mkdir(parents=True, exist_ok=True)
        (tmp_path / carpeta / "x.py").write_text("def f():\n    pass\n", encoding="utf-8")
    (tmp_path / "LEEME.md").write_text("# Hola\n", encoding="utf-8")
    (tmp_path / "otro.txt").write_text("no se indexa\n", encoding="utf-8")
    rutas = [p.relative_to(tmp_path).as_posix() for p in indexar.archivos(tmp_path)]
    assert rutas == ["LEEME.md", "app/x.py"]


def test_fuera_del_entorno_de_poetry_termina_con_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(indexar, "VENV_POETRY", tmp_path / "otro-venv")  # el intérprete actual ya no es "el de Poetry"
    assert indexar.main() == 1
    assert indexar.COMANDO in capsys.readouterr().err


def test_indexa_en_chroma_y_reindexa_desde_cero(tmp_path):
    _requiere_rag()
    import chromadb
    from chromadb.config import Settings

    repo = tmp_path / "repo"
    (repo / "app").mkdir(parents=True)
    (repo / "app" / "x.py").write_text(PY, encoding="utf-8")
    (repo / "LEEME.md").write_text("# Presupuesto\n\nRegistra gastos.\n", encoding="utf-8")
    carpeta = tmp_path / ".chroma"

    assert indexar.indexar(repo, carpeta) == 4
    (repo / "app" / "x.py").unlink()
    assert indexar.indexar(repo, carpeta) == 1  # reindexado completo: no quedan fragmentos viejos

    cliente = chromadb.PersistentClient(path=str(carpeta), settings=Settings(anonymized_telemetry=False))
    coleccion = cliente.get_collection(indexar.COLECCION)
    assert coleccion.configuration["hnsw"]["space"] == "cosine"
    guardado = coleccion.get(include=["documents", "metadatas"])
    assert guardado["ids"] == ["LEEME.md:1"]
    assert guardado["documents"][0].startswith("# LEEME.md · Presupuesto\n")
    assert guardado["metadatas"][0] == {"ruta": "LEEME.md", "nombre": "Presupuesto", "tipo": "markdown",
                                        "inicio": 1, "fin": 3}


# --- rag/buscar.py -------------------------------------------------------------------------------


def test_buscar_sin_indice_lanza_runtime_error(tmp_path):
    _requiere_rag()
    from rag import buscar

    with pytest.raises(RuntimeError, match=r"^No hay índice\. Ejecuta: poetry run python rag/indexar\.py$"):
        buscar.buscar("lo que sea", carpeta=tmp_path / "no_existe")
    assert not (tmp_path / "no_existe").exists()  # no crea la carpeta

    import chromadb
    from chromadb.config import Settings

    chromadb.PersistentClient(path=str(tmp_path / "vacia"), settings=Settings(anonymized_telemetry=False))
    with pytest.raises(RuntimeError, match="No hay índice"):
        buscar.buscar("lo que sea", carpeta=tmp_path / "vacia")  # carpeta sin la colección


def test_buscar_devuelve_metadatos_distancia_y_fragmento(tmp_path):
    _requiere_rag()
    from rag import buscar

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "gatos.md").write_text("# Gatos\n\nLos gatos son felinos domésticos que maúllan.\n", encoding="utf-8")
    (repo / "sumas.py").write_text("def sumar(a, b):\n    return a + b\n", encoding="utf-8")
    indexar.indexar(repo, tmp_path / ".chroma")

    resultados = buscar.buscar("felinos que maúllan", n=2, carpeta=tmp_path / ".chroma")
    assert [r["ruta"] for r in resultados] == ["gatos.md", "sumas.py"]
    primero = resultados[0]
    assert set(primero) == {"ruta", "nombre", "tipo", "inicio", "fin", "distancia", "fragmento"}
    assert primero["fragmento"].startswith("# gatos.md · Gatos\n")
    assert primero["distancia"] == round(primero["distancia"], 3) < resultados[1]["distancia"]
    assert buscar.linea(primero) == f"{primero['distancia']:.3f}  gatos.md:1-3  (Gatos)"


def test_el_modelo_es_multilingue_pregunta_en_ingles_encuentra_texto_en_espanol(tmp_path):
    _requiere_rag()
    from rag import buscar

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "rutas.md").write_text("# Rutas\n\nSe bloquean las rutas que salen fuera del proyecto.\n", encoding="utf-8")
    (repo / "montos.md").write_text("# Montos\n\nLos montos se guardan en céntimos.\n", encoding="utf-8")
    indexar.indexar(repo, tmp_path / ".chroma")
    primero, _ = buscar.buscar("how are paths outside the project blocked", n=2, carpeta=tmp_path / ".chroma")
    assert primero["ruta"] == "rutas.md"
