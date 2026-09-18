"""In-process state.

A plain dict, so it dies on reload and does not survive multiple uvicorn
workers. Correct for a scaffold; this wants Redis or a table before it is
product-grade.
"""

import json
from pathlib import Path
from typing import Any

from models import JobStatus, Product, Settings

EMBEDDING_MODEL = "jina-embeddings-v3"
EMBEDDING_DIMS = 1024
USD_PER_1K_TOKENS = 0.00002

_DATA = Path(__file__).parent / "data" / "products.json"

# The indexed corpus. Dummy rows stand in for what Elasticsearch would hold.
products: list[Product] = [Product(**row) for row in json.loads(_DATA.read_text())]

settings = Settings(
    k=10,  # matches the recall@10 objective
    embedding_model=EMBEDDING_MODEL,
    dims=EMBEDDING_DIMS,
    index="fovea-products",
)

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
