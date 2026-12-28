import asyncio
from collections.abc import Sequence

from app.embedding_model import MODEL_NAME, load_model


class Embedder:
    """Turns text into vectors on the local CPU. Create one per process and share it."""

    model_name = MODEL_NAME

    def __init__(self, cache_dir: str) -> None:
        self._model = load_model(cache_dir)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        # The model is CPU-bound, so it runs in a thread to keep the API responsive.
        return await asyncio.to_thread(self._embed, list(texts))

    def _embed(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(texts)]
