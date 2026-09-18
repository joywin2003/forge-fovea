"""Query-side embedding.

The index was built with ``jinaai/jina-embeddings-v5-text-small``, so a typed
query has to be embedded with *that* model to land in the same space as the
1.2M document vectors. Anything else — a different model, or the right model
with the wrong prompt — produces a vector that is numerically valid, retrieves
confidently, and is meaningless.

The encoder is asymmetric: queries need ``prompt_name="query"`` and documents
need the document prompt. Using the document prompt on a query does not error,
it just quietly collapses relevance, which is the worst kind of bug to have in
a retrieval path. The one place that decision is made is ``embed_query`` below.

Cost: inference is local, so the marginal dollar cost of a query is zero. The
cost reported per query is what the same tokens would cost at the hosted rate in
``store.USD_PER_1K_TOKENS`` — that is the number worth comparing against a
managed vector service, and it is labelled `priced` rather than `spent`
everywhere it surfaces.
"""

import threading
import time
from pathlib import Path

import numpy as np

MODEL_NAME = "jinaai/jina-embeddings-v5-text-small"
DIMS = 1024

# Probe vectors embedded earlier by the benchmark and optimizer tooling. Loaded
# as a text -> vector map so a benchmark over the saved probes needs no model at
# all, and so the first live query on a cold process is not the one that pays the
# model load if it happens to be a known probe.
_CACHES = (
    Path(__file__).resolve().parents[1] / "optimizer" / "generated_probes.npz",
    Path(__file__).resolve().parents[1] / "optimizer" / "vendor" / "indexed_query_embeddings.npz",
)

_model = None
_model_lock = threading.Lock()
_model_load_ms: float | None = None

_cache: dict[str, np.ndarray] | None = None
_cache_lock = threading.Lock()


class EmbeddingError(Exception):
    """The query could not be turned into a vector."""


def cached_vectors() -> dict[str, np.ndarray]:
    """Text -> unit vector, from the saved probe caches.

    Vectors of the wrong width are skipped rather than trusted: a 768-dim row in
    one of these files would be from a different model, and mixing it in is
    exactly the silent-nonsense case this module exists to prevent.
    """
    global _cache
    with _cache_lock:
        if _cache is not None:
            return _cache
        mapping: dict[str, np.ndarray] = {}
        for path in _CACHES:
            if not path.exists():
                continue
            try:
                data = np.load(path, allow_pickle=True)
                texts = [str(text) for text in data["query_texts"]]
                vectors = np.asarray(data["vectors"], dtype=np.float32)
            except (KeyError, OSError, ValueError):
                continue
            if vectors.ndim != 2 or vectors.shape[1] != DIMS:
                continue
            for text, vector in zip(texts, vectors):
                mapping.setdefault(text, vector)
        _cache = mapping
        return _cache


def model_state() -> dict:
    """Whether the encoder is loaded, for the admin surface. Deliberately does
    not load it: this is called by pages that poll."""
    return {
        "model": MODEL_NAME,
        "dims": DIMS,
        "loaded": _model is not None,
        "load_ms": _model_load_ms,
        "cached_queries": len(cached_vectors()),
    }


def load_model():
    """The encoder, loaded once per process and held.

    Loading is tens of seconds and gigabytes of RAM, so it happens on the first
    query that needs it rather than at import — the API has to start and serve
    `/health` and `/documents` on a machine that never runs a search.
    """
    global _model, _model_load_ms
    with _model_lock:
        if _model is not None:
            return _model
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as error:
            raise EmbeddingError(
                "sentence-transformers and torch are required to embed queries: "
                "pip install -r requirements.txt"
            ) from error

        started = time.perf_counter()
        try:
            _model = SentenceTransformer(MODEL_NAME, trust_remote_code=True)
        except Exception as error:  # noqa: BLE001 - surfaces as a 503, not a 500
            raise EmbeddingError(f"could not load {MODEL_NAME}: {error}") from error
        _model_load_ms = round((time.perf_counter() - started) * 1000, 1)
        print(f"[embedding] {MODEL_NAME} loaded in {_model_load_ms / 1000:.0f}s", flush=True)
        return _model


def estimate_tokens(text: str) -> int:
    """~4 characters per token. Close enough to price a query, and it costs
    nothing; the tokenizer would be exact but needs the model loaded."""
    return max(1, len(text) // 4)


def embed_query(text: str, allow_cache: bool = True) -> tuple[list[float], float, bool]:
    """Embed one query. Returns the vector, milliseconds spent, and whether the
    answer came from the probe cache rather than the model."""
    if not text.strip():
        raise EmbeddingError("cannot embed an empty query")

    started = time.perf_counter()
    if allow_cache:
        hit = cached_vectors().get(text)
        if hit is not None:
            return hit.tolist(), round((time.perf_counter() - started) * 1000, 2), True

    model = load_model()
    try:
        vector = model.encode(
            [text],
            task="retrieval",
            # The query-side prompt. Not optional: the document prompt would
            # return a vector that retrieves the wrong neighbours confidently.
            prompt_name="query",
            normalize_embeddings=True,
            convert_to_numpy=True,
        )[0]
    except Exception as error:  # noqa: BLE001
        raise EmbeddingError(f"encoding failed: {error}") from error

    if vector.shape[0] != DIMS:
        raise EmbeddingError(f"{MODEL_NAME} returned {vector.shape[0]} dims, index expects {DIMS}")

    return (
        [float(value) for value in vector],
        round((time.perf_counter() - started) * 1000, 2),
        False,
    )


def embed_queries(texts: list[str], allow_cache: bool = True) -> tuple[list[list[float]], float]:
    """Batch form, for a benchmark's probes. One `encode` call for everything the
    cache did not already have — a hundred separate calls costs several times
    more than one batched call."""
    started = time.perf_counter()
    cache = cached_vectors() if allow_cache else {}
    vectors: list[list[float] | None] = [None] * len(texts)
    missing = []

    for position, text in enumerate(texts):
        hit = cache.get(text)
        if hit is not None:
            vectors[position] = hit.tolist()
        else:
            missing.append(position)

    if missing:
        model = load_model()
        try:
            encoded = model.encode(
                [texts[position] for position in missing],
                task="retrieval",
                prompt_name="query",
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        except Exception as error:  # noqa: BLE001
            raise EmbeddingError(f"encoding failed: {error}") from error
        for position, vector in zip(missing, encoded):
            vectors[position] = [float(value) for value in vector]

    return [vector for vector in vectors if vector is not None], round(
        (time.perf_counter() - started) * 1000, 2
    )
