"""Which embedding model we use and how to load it.

Kept free of other app imports so the Docker build can cache the model download separately.
"""

import os

from fastembed import TextEmbedding

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIM = 384
DEFAULT_CACHE_DIR = ".cache/models"


def load_model(cache_dir: str | None = None) -> TextEmbedding:
    """Load the model, downloading it (about 90 MB) only if it is not in the cache folder."""
    return TextEmbedding(
        MODEL_NAME, cache_dir=cache_dir or os.environ.get("MODEL_CACHE_DIR", DEFAULT_CACHE_DIR)
    )


if __name__ == "__main__":
    load_model()
    print(f"{MODEL_NAME} is ready")
