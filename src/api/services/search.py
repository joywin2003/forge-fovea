"""Search — real hybrid retrieval against Elasticsearch.

The path, end to end: embed the query with the index's own encoder, ask
Elasticsearch for BM25 over ``text`` and kNN over ``embedding`` fused by RRF,
reshape the hits into the API contract, and record what the query cost in the
SQLite query log.

Every measured query is logged, live searches included, because the admin
benchmark surface reports cost-per-query and p95 latency over *real traffic* and
not only over benchmark probes. The log write is deliberately last and
deliberately non-fatal: a failure to record a query is not a reason to fail the
search the user asked for.
"""

import time

import db
import store
from models import RetrievalDetail, SearchResponse, SearchResult
from services import elastic
from services.embedding import EmbeddingError, embed_query, estimate_tokens


def _parameter(name: str, fallback):
    """Read a tuned parameter, falling back if the optimizer has not set it.

    `store.parameters` is whatever the backend last settled on, so it is a plain
    dict that may or may not carry a given knob.
    """
    value = store.parameters.get(name, fallback)
    return value if isinstance(value, (int, float)) else fallback


def _results(hits: list[dict]) -> list[SearchResult]:
    """Elasticsearch hits into the response contract.

    `product_id` falls back to `_id` because the benchmark tooling indexed the
    ASIN as the document id as well as a field, and a hit missing the field is
    still identifiable.
    """
    results = []
    for hit in hits:
        source = hit.get("_source", {})
        title, description = elastic.split_text(str(source.get(elastic.TEXT_FIELD, "")))
        results.append(
            SearchResult(
                product_id=str(source.get("product_id") or hit.get("_id") or ""),
                title=title,
                description=description,
                score=round(float(hit.get("_score") or 0.0), 6),
            )
        )
    return results


def _answer_line(query: str, hits: int, mode: str, documents: int) -> str:
    """One templated sentence. Nothing is generated — there is no language model
    in this path, and saying so is better than implying one."""
    if hits == 0:
        return f'Nothing in the index matches "{query}".'
    how = {
        "hybrid": "BM25 and vector search, fused by RRF",
        "knn": "vector search",
        "bm25": "BM25",
    }.get(mode, mode)
    return (
        f'Top {hits} of {documents:,} products for "{query}", by {how}, closest first.'
    )


def run_search(query: str, mode: str = "hybrid", index: str | None = None) -> SearchResponse:
    """Answer one query and record what it cost."""
    k = store.settings.k
    index = index or elastic.default_index()
    num_candidates = int(_parameter("knn_num_candidates", 200))
    rank_constant = int(_parameter("rrf_rank_constant", 60))

    started = time.perf_counter()
    vector: list[float] | None = None
    embed_ms = 0.0
    cached = False
    tokens = estimate_tokens(query)

    if mode != "bm25":
        # A model failure here is fatal to the request: BM25-only results
        # silently substituted for hybrid ones would misreport what was measured.
        vector, embed_ms, cached = embed_query(query)

    body = elastic.body_for(mode, query, vector, k, num_candidates, rank_constant)
    hits, took, _ = elastic.timed_search(index, body)
    latency_ms = round((time.perf_counter() - started) * 1000, 2)

    results = _results(hits)
    # Priced, not spent: inference is local and free. This is what the same
    # tokens would cost at the hosted rate, which is the comparable number.
    cost_usd = round(tokens / 1000 * store.USD_PER_1K_TOKENS, 10)

    try:
        db.log_query(
            kind="search",
            query=query,
            index_name=index,
            mode=mode,
            k=k,
            num_candidates=num_candidates,
            hit_count=len(results),
            latency_ms=latency_ms,
            embed_ms=embed_ms,
            es_took_ms=float(took),
            embed_tokens=tokens,
            cost_usd=cost_usd,
            top_product_ids=[result.product_id for result in results],
        )
    except Exception as error:  # noqa: BLE001 - logging must not fail a search
        print(f"[search] could not log query: {error}", flush=True)

    return SearchResponse(
        query=query,
        answer=_answer_line(query, len(results), mode, store.indexed_documents()),
        results=results,
        took_ms=int(latency_ms),
        k=k,
        retrieval=RetrievalDetail(
            mode=mode,
            index=index,
            num_candidates=num_candidates,
            es_took_ms=float(took),
            embed_ms=embed_ms,
            embed_tokens=tokens,
            cost_usd=cost_usd,
            cached_vector=cached,
            embedding_model=store.EMBEDDING_MODEL,
        ),
    )


__all__ = ["EmbeddingError", "run_search"]
