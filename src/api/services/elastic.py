"""Elasticsearch access for the search and benchmark paths.

The transport is the same vendored ``Client`` the optimizer uses (urllib, basic
auth or API key, tolerant of the local self-signed certificate), so there is one
place that knows how to reach the cluster and one set of credentials to get
wrong.

What the index actually holds, which decides everything below: ``product_id``
(keyword), ``product_locale`` (keyword), ``text`` (analysed) and ``embedding``
(1024-dim ``dense_vector``, DiskBBQ, cosine). There is no title, description,
price or category field — ``text`` is the product's title, brand, colour and
first bullets joined with ``" | "``. ``split_text`` below is what turns that back
into the title/description pair the API contract promises.
"""

import os
import time
import urllib.error
from typing import Any

from optimizer import service
from optimizer.engine import ConfigurationError, index_path

# The vector field and the analysed fields, as mapped. Not configurable: a wrong
# value here fails at query time with a mapping error, which is better than a
# setting that silently retrieves nothing.
#
# TEXT_FIELDS is a list because the ESCI index maps the product text as separate
# `title` and `description` fields. Matching a single field that the index does
# not map is NOT a mapping error - Elasticsearch returns zero hits - so the BM25
# leg of a hybrid query fails silently and the fused result is kNN-only.
VECTOR_FIELD = "embedding"
TEXT_FIELDS = ["title", "description"]

# Indexes built by the older ingest job joined the product text into one field.
# Kept so those indexes still return titles.
LEGACY_TEXT_FIELD = "text"

# Everything a SearchResult needs, for whichever of the two layouts is indexed.
SOURCE_FIELDS = ["product_id", *TEXT_FIELDS, LEGACY_TEXT_FIELD]


def title_description(source: dict) -> tuple[str, str]:
    """A hit's `_source` into (title, description), for either index layout."""
    title = str(source.get("title") or "")
    description = str(source.get("description") or "")
    if title or description:
        return title, description
    # An index from the older ingest job, which joined the product text into one
    # field instead of mapping title and description separately.
    return split_text(str(source.get(LEGACY_TEXT_FIELD, "")))


def text_query(text: str) -> dict:
    """BM25 over the product text. `title` is boosted because an ESCI query is
    usually the shopper's paraphrase of a title, not of the bullet points."""
    return {"multi_match": {"query": text, "fields": ["title^2", "description"]}}


class SearchError(Exception):
    """The cluster could not answer. Surfaces as a 502 or 503, never a 500."""


def default_index() -> str:
    """ELASTIC_INDEX names the index for the product path; the DiskBBQ index is
    the default because it is the one the optimizer profiles and tunes."""
    return (
        os.environ.get("ELASTIC_INDEX")
        or os.environ.get("ELASTICSEARCH_INDEX")
        or "esci-products-diskbbq"
    )


def configured() -> bool:
    return service.configured()


def client():
    try:
        return service.client()
    except ConfigurationError as error:
        raise SearchError(str(error)) from error


def request(method: str, path: str, payload: Any = None) -> dict:
    """One cluster call, with every transport failure mapped to SearchError so
    routes never leak a urllib traceback."""
    try:
        return client().request(method, path, payload)
    except urllib.error.HTTPError as error:
        try:
            body = error.read().decode()[:400]
        except Exception:  # noqa: BLE001
            body = ""
        raise SearchError(f"Elasticsearch HTTP {error.code}: {body}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise SearchError(f"cannot reach Elasticsearch: {error}") from error


def split_text(text: str) -> tuple[str, str]:
    """``text`` back into (title, description).

    The ingest joined the product's fields with `" | "`, title first, so the
    first segment is the title and the remainder is the description. A row with
    no separator is all title and an empty description, which is honest — there
    is nothing else in the document to show.
    """
    head, separator, tail = text.partition(" | ")
    if not separator:
        return text.strip(), ""
    return head.strip(), tail.strip()


# --- query bodies ---------------------------------------------------------


def hybrid_body(vector: list[float], text: str, k: int, num_candidates: int,
                rank_constant: int = 60) -> dict:
    """BM25 over ``text`` and kNN over ``embedding``, fused by reciprocal rank.

    RRF rather than adding the two scores: BM25 scores are unbounded and cosine
    scores are not, so a sum is dominated by whichever happens to be on a larger
    scale for that query. RRF only uses the rank each retriever assigns, which is
    why it needs no per-query weight tuning.

    `rank_window_size` is deliberately deeper than `k`: fusing only the top k of
    each list throws away the documents one retriever ranked 12th and the other
    ranked 3rd, which are exactly the ones hybrid retrieval is for.
    """
    return {
        "retriever": {
            "rrf": {
                "retrievers": [
                    {"standard": {"query": text_query(text)}},
                    {
                        "knn": {
                            "field": VECTOR_FIELD,
                            "query_vector": vector,
                            "k": k,
                            "num_candidates": num_candidates,
                        }
                    },
                ],
                "rank_constant": rank_constant,
                "rank_window_size": max(k * 5, 50),
            }
        },
        "_source": SOURCE_FIELDS,
        "size": k,
    }


def knn_body(vector: list[float], k: int, num_candidates: int) -> dict:
    return {
        "knn": {
            "field": VECTOR_FIELD,
            "query_vector": vector,
            "k": k,
            "num_candidates": num_candidates,
        },
        "_source": SOURCE_FIELDS,
        "size": k,
    }


def bm25_body(text: str, k: int) -> dict:
    return {
        "query": text_query(text),
        "_source": SOURCE_FIELDS,
        "size": k,
    }


def body_for(mode: str, text: str, vector: list[float] | None, k: int,
             num_candidates: int, rank_constant: int = 60) -> dict:
    if mode == "bm25":
        return bm25_body(text, k)
    if vector is None:
        raise SearchError(f"mode {mode!r} needs a query vector")
    if mode == "knn":
        return knn_body(vector, k, num_candidates)
    if mode == "hybrid":
        return hybrid_body(vector, text, k, num_candidates, rank_constant)
    raise SearchError(f"unknown retrieval mode {mode!r}")


def run_search(index: str, body: dict) -> tuple[list[dict], int, dict]:
    """Execute one search. Returns hits, server-reported ``took``, and the raw
    response for anything a caller wants that is not a hit."""
    response = request("POST", index_path(index) + "/_search", body)
    if response.get("timed_out"):
        raise SearchError("Elasticsearch reported a timeout; the result is partial")
    failed = response.get("_shards", {}).get("failed", 0)
    if failed:
        raise SearchError(f"{failed} shard(s) failed; the result is partial")
    return response.get("hits", {}).get("hits", []), int(response.get("took", 0)), response


def timed_search(index: str, body: dict) -> tuple[list[dict], int, float]:
    """As `run_search`, plus the client-side wall clock. Both numbers matter:
    `took` is the cluster's own time and excludes transport, and the wall clock is
    what the request actually cost."""
    started = time.perf_counter()
    hits, took, _ = run_search(index, body)
    return hits, took, round((time.perf_counter() - started) * 1000, 2)


# --- index introspection --------------------------------------------------


def index_stats(index: str) -> dict:
    """Document count and on-disk size for one index, from the cluster itself.

    This is the storage half of the cost picture, and it is read live rather than
    stored: the index is 1.2M documents that this API does not own or write, so a
    number cached in our own database would only ever be stale.
    """
    response = request("GET", index_path(index) + "/_stats/store,docs")
    entry = response.get("indices", {}).get(index)
    if entry is None:
        # An alias resolves to a differently named concrete index.
        entries = list(response.get("indices", {}).values())
        entry = entries[0] if entries else {}
    total = entry.get("total", {})
    docs = total.get("docs", {})
    store_stats = total.get("store", {})
    return {
        "index": index,
        "documents": int(docs.get("count", 0)),
        "deleted": int(docs.get("deleted", 0)),
        "size_bytes": int(store_stats.get("size_in_bytes", 0)),
    }


def cluster_info() -> dict:
    info = request("GET", "/")
    return {
        "cluster": info.get("cluster_name"),
        "version": info.get("version", {}).get("number"),
        "url": service.cluster_args().url,
    }
