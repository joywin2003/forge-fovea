"""In-process state.

A plain dict, so it dies on reload and does not survive multiple uvicorn
workers. Correct for a scaffold; this wants Redis or a table before it is
product-grade.
"""

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from models import JobStatus, Product, Settings

# The model the index was actually built with. Changing this string does not
# change the index; it would only make the API misreport what the vectors are.
EMBEDDING_MODEL = "jinaai/jina-embeddings-v5-text-small"
EMBEDDING_DIMS = 1024
# Hosted embedding rate, used to price queries. Local inference costs nothing,
# so every figure derived from this is labelled "priced", not "spent".
USD_PER_1K_TOKENS = 0.00002


def default_index() -> str:
    return (
        os.environ.get("ELASTIC_INDEX")
        or os.environ.get("ELASTICSEARCH_INDEX")
        or "esci-products-diskbbq"
    )


_DATA = Path(__file__).parent / "data" / "products.json"

# The fallback corpus, only reachable when the cluster is unavailable. Real
# retrieval reads Elasticsearch; these rows exist so the API still starts and
# renders on a machine with no cluster.
products: list[Product] = [Product(**row) for row in json.loads(_DATA.read_text())]

settings = Settings(
    k=10,  # matches the recall@10 objective
    embedding_model=EMBEDDING_MODEL,
    dims=EMBEDDING_DIMS,
    index=default_index(),
)

# Document count, cached: it backs a sentence in every search answer, and the
# index is 1.2M rows this process neither owns nor writes, so asking the cluster
# on every query would be a network round trip to render a number that changes
# approximately never.
_COUNT_TTL_SECONDS = 300
_count: tuple[float, int] | None = None
_count_lock = threading.Lock()


def indexed_documents() -> int:
    """How many documents the search index holds, or the fallback corpus size if
    the cluster cannot be reached."""
    global _count
    with _count_lock:
        if _count is not None and time.monotonic() - _count[0] < _COUNT_TTL_SECONDS:
            return _count[1]
    try:
        from services import elastic

        total = elastic.index_stats(settings.index)["documents"]
    except Exception:  # noqa: BLE001 - a count is never worth failing a search for
        return len(products)
    with _count_lock:
        _count = (time.monotonic(), total)
    return total

jobs: dict[str, JobStatus] = {}

# Lifetime spend for the index, accrued across every ingest.
total_cost_usd: float = 0.0

# Whatever the backend settled on. Read-only to the UI.
parameters: dict[str, Any] = {
    "retrieval": "hybrid",
    "rrf_rank_constant": 60,
    "bm25_weight": 0.35,
    "vector_weight": 0.65,
    "knn_num_candidates": 200,
    "min_score": 0.18,
}
parameters_tuned_at: str | None = None
parameters_tuned_from_job: str | None = None
