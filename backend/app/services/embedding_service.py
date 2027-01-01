from functools import lru_cache
from math import isfinite

from fastembed import TextEmbedding


# Embedding configuration
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSIONS = 384
EMBEDDING_BATCH_SIZE = 32


@lru_cache(maxsize=1)
def get_embedding_model() -> TextEmbedding:
    """
    Load the embedding model once and reuse it.

    The first call downloads the model if it is not
    already available in the local model cache.
    """

    return TextEmbedding(
        model_name=EMBEDDING_MODEL
    )


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Convert a list of text strings into embeddings.

    Returns one 384-dimensional vector per input text.
    The original input order is preserved.
    """

    if not texts:
        return []

    for index, text in enumerate(texts):
        if not isinstance(text, str):
            raise TypeError(
                f"Input at index {index} must be a string."
            )

        if not text.strip():
            raise ValueError(
                f"Input at index {index} is empty."
            )

    model = get_embedding_model()

    embeddings = model.embed(
        texts,
        batch_size=EMBEDDING_BATCH_SIZE,
    )

    vectors = [
        embedding.tolist()
        for embedding in embeddings
    ]

    if len(vectors) != len(texts):
        raise RuntimeError(
            "Embedding count does not match input count."
        )

    for index, vector in enumerate(vectors):
        if len(vector) != EMBEDDING_DIMENSIONS:
            raise RuntimeError(
                f"Unexpected embedding dimensions at index {index}: "
                f"{len(vector)}"
            )

        if not all(isfinite(value) for value in vector):
            raise RuntimeError(
                f"Non-finite embedding value at index {index}."
            )

    return vectors


def embed_text(text: str) -> list[float]:
    """
    Generate an embedding for a single text.
    """

    vectors = embed_texts([text])
    return vectors[0]