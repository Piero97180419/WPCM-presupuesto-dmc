"""Función de embeddings del RAG: modelo multilingüe, para que una pregunta en inglés encuentre código en español.

Modelo: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 (más de 50 idiomas, 384 dimensiones),
ejecutado con fastembed sobre ONNX (sin PyTorch). La primera vez se descarga a ~/.cache/fastembed.
indexar.py y buscar.py usan la misma: un índice hecho con un modelo solo se puede consultar con ese modelo.
"""

from pathlib import Path
from typing import Any

import numpy as np
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from chromadb.utils.embedding_functions import register_embedding_function

MODELO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
CACHE = Path.home() / ".cache" / "fastembed"  # por defecto fastembed usa una carpeta temporal y lo bajaría otra vez


@register_embedding_function
class EmbeddingMultilingue(EmbeddingFunction[Documents]):
    def __init__(self, modelo: str = MODELO) -> None:
        from fastembed import TextEmbedding

        self.modelo = modelo
        self._modelo = TextEmbedding(model_name=modelo, cache_dir=str(CACHE))

    def __call__(self, input: Documents) -> Embeddings:  # "input": nombre que exige la interfaz de Chroma
        return [np.asarray(vector, dtype=np.float32) for vector in self._modelo.embed(list(input))]

    @staticmethod
    def name() -> str:
        return "presupuesto-fastembed-multilingue"

    def get_config(self) -> dict[str, Any]:
        return {"modelo": self.modelo}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "EmbeddingMultilingue":
        return EmbeddingMultilingue(config.get("modelo", MODELO))

    def default_space(self) -> str:
        return "cosine"
