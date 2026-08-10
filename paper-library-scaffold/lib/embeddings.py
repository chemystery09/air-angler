"""Local sentence embeddings with an on-disk cache keyed by text hash.

Caching means rebuilding the index after adding one new paper doesn't
re-embed the rest of the corpus (NFR-4) -- only chunk texts whose hash isn't
already cached get a model forward pass. Fully offline after the first model
download (§5.2).
"""
from __future__ import annotations

import hashlib
import pathlib

import numpy as np

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIM = 384

_model = None


def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer(MODEL_NAME)
    return _model


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def embed_chunks(texts: list[str], cache_path: pathlib.Path) -> list[np.ndarray]:
    """Return one float32 embedding vector per input text, in order."""
    cache_path = pathlib.Path(cache_path)
    hashes = [_hash_text(t) for t in texts]

    existing_hashes: list[str] = []
    existing_vectors = np.zeros((0, EMBEDDING_DIM), dtype=np.float32)
    if cache_path.exists():
        data = np.load(cache_path, allow_pickle=True)
        existing_hashes = list(data["hashes"])
        existing_vectors = data["vectors"]

    cache_index = {h: i for i, h in enumerate(existing_hashes)}
    missing = [(h, t) for h, t in zip(hashes, texts) if h not in cache_index]

    if missing:
        model = _get_model()
        new_vecs = model.encode(
            [t for _, t in missing], normalize_embeddings=True, show_progress_bar=False
        )
        new_vecs = np.asarray(new_vecs, dtype=np.float32)

        all_hashes = existing_hashes + [h for h, _ in missing]
        all_vectors = np.concatenate([existing_vectors, new_vecs], axis=0)

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(cache_path, hashes=np.array(all_hashes, dtype=object), vectors=all_vectors)

        cache_index = {h: i for i, h in enumerate(all_hashes)}
        existing_vectors = all_vectors

    return [existing_vectors[cache_index[h]] for h in hashes]
