r"""Realistic probe queries, generated on request by Claude on Amazon Bedrock.

Why this exists: the saved probe vectors in ``vendor/indexed_query_embeddings.npz`` are
embeddings of *product text* — the ``query_text`` column of
``vendor/benchmark_examples.csv`` is a product's own title, brand, colour and bullets,
not anything a person typed. That makes the benchmark self-retrieval: the query sits
almost on top of its target document, so nearly any kNN parameter setting recovers the
true top-k and measured recall saturates near 1.0. Tuning against it largely measures
how easy the task is.

This module asks Claude to turn each product into the query a shopper would actually
type, then embeds those queries with the **same** model the index was built with and the
**query-side prompt** its asymmetric encoder requires (``prompt_name="query"``; encoding
a query with the document prompt collapses relevance — the catalog side lives in the benchmark tree's ``embed_esci.py``).

Two things are cached because both are slow and neither changes per run: the generated
queries with their vectors (on disk, ``generated_probes.npz``), and the embedding model
itself (in process). A tuning run that asks for generated probes therefore pays the
Bedrock and model-load cost once, not per request.
"""

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE / "vendor" / "benchmark_examples.csv"
PROBE_CACHE = HERE / "generated_probes.npz"

EMBEDDING_MODEL = "jinaai/jina-embeddings-v5-text-small"

# Claude on Bedrock. This account is entitled to Opus 4.5, Sonnet 4.6/4.5 and Haiku 4.5;
# the Opus 5 / Sonnet 5 / Fable ids return AccessDeniedException, so they are not
# defaults here. Cross-region inference-profile ids ("us." prefix) are what the account
# has provisioned — the bare "anthropic.*" ids are not entitled.
BEDROCK_MODEL = "us.anthropic.claude-opus-4-5-20251101-v1:0"
BEDROCK_REGION = "us-east-1"

# Bedrock bearer token, read from the environment. It used to be a literal here; it is
# a real cloud credential with billing attached, and this tree is a submission, so it
# now comes from .env like every other key. That old value should be treated as leaked
# and rotated.
BEDROCK_API_KEY = os.environ.get("AWS_BEARER_TOKEN_BEDROCK")

SYSTEM = (
    "You write realistic e-commerce search queries. You are given catalog products; "
    "you produce the words a real shopper would type into a search box to find each one."
)

INSTRUCTIONS = """For each numbered product below, write the search query a real shopper would type to find it.

Rules:
- 2 to 7 words. Shoppers type fragments, not sentences.
- Lowercase, no punctuation beyond what a person would actually type.
- Never restate the product title. If your query is a substring of the title, it is wrong.
- Include a distinguishing attribute (size, colour, quantity, material, compatibility) only
  when a shopper searching for this product would genuinely include it.
- Include brand only where shoppers search by brand for that category.
- Omit SKUs and model numbers unless the product is the kind of part people look up by number.
- Vary the phrasing across items: some head terms, some longer-tail intent.

Return ONLY a JSON array, no prose, no code fence:
[{"i": <the product number>, "query": "<the query>"}, ...]

Products:
"""

_EMBEDDER = None
_EMBEDDER_LOCK = threading.Lock()


class QueryError(Exception):
    """A caller-correctable problem generating or embedding probe queries."""


def product_text(row, n_bullets=2, char_cap=600):
    """The document text as the index was built, for prompting context only."""
    parts = []
    title = str(row.get("product_title") or "").strip()
    if title:
        parts.append(title)
    brand = str(row.get("product_brand") or "").strip()
    if brand and brand.lower() not in title.lower():
        parts.append(brand)
    colour = str(row.get("product_color") or "").strip()
    if colour and colour.lower() != "nan":
        parts.append(colour)
    bullets = str(row.get("product_bullet_point") or "").strip()
    if bullets and bullets.lower() != "nan":
        chunks = [chunk.strip() for chunk in bullets.split("\n") if chunk.strip()] or [bullets]
        parts.extend(chunks[:n_bullets])
    return " | ".join(part for part in parts if part and part.lower() != "nan")[:char_cap]


def bedrock_client(region=BEDROCK_REGION, api_key=None):
    try:
        import boto3
    except ImportError as error:
        raise QueryError("boto3 is required to generate queries: pip install boto3") from error

    # The Bedrock API key is a bearer token; botocore reads it from this variable
    # instead of looking for SigV4 credentials. An explicitly passed key wins; with
    # neither that nor the variable, boto3 would fall through to a SigV4 credential
    # search and fail somewhere less legible than here.
    token = api_key or BEDROCK_API_KEY
    if token:
        os.environ.setdefault("AWS_BEARER_TOKEN_BEDROCK", token)
    elif not os.environ.get("AWS_ACCESS_KEY_ID"):
        raise QueryError("set AWS_BEARER_TOKEN_BEDROCK in .env to generate queries with Bedrock")
    return boto3.client("bedrock-runtime", region_name=region)


def parse_queries(text, expected):
    """Pull the JSON array out of a reply, tolerating a stray fence or preamble."""
    try:
        parsed = json.loads(text)
    except ValueError:
        match = re.search(r"\[.*\]", text, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON array in reply: {text[:200]}")
        parsed = json.loads(match.group(0))
    queries = {}
    for entry in parsed:
        index, query = entry.get("i"), str(entry.get("query", "")).strip()
        if isinstance(index, int) and query and index in expected:
            queries[index] = query
    return queries


def generate_batch(client, model, batch, retries=3):
    """One Bedrock call for a batch of (index, product text) pairs."""
    listing = "\n".join(f"{index}. {text}" for index, text in batch)
    expected = {index for index, _ in batch}
    for attempt in range(retries):
        try:
            response = client.converse(
                modelId=model,
                system=[{"text": SYSTEM}],
                messages=[{"role": "user", "content": [{"text": INSTRUCTIONS + listing}]}],
                inferenceConfig={"maxTokens": 2000, "temperature": 1.0},
            )
            reply = "".join(block.get("text", "") for block in response["output"]["message"]["content"])
            queries = parse_queries(reply, expected)
            missing = expected - queries.keys()
            if missing and attempt < retries - 1:
                raise ValueError(f"reply omitted products {sorted(missing)}")
            return queries
        except Exception as error:  # noqa: BLE001 - retry any transient Bedrock or parse failure
            if attempt == retries - 1:
                print(f"[queries] batch failed after {retries} attempts: {error}", file=sys.stderr)
                return {}
            time.sleep(2**attempt)
    return {}


def embedder(device=None):
    """The index's embedding model, loaded once per process.

    The catalog-side encoder exits without CUDA because it encodes 1.2M documents.
    A hundred short queries is fine on CPU, so this loader allows it.
    """
    global _EMBEDDER
    with _EMBEDDER_LOCK:
        if _EMBEDDER is not None:
            return _EMBEDDER
        try:
            import torch
            from sentence_transformers import SentenceTransformer
        except ImportError as error:
            raise QueryError("sentence-transformers and torch are required to embed queries") from error
        resolved = device or ("cuda" if torch.cuda.is_available() else "cpu")
        dtype = torch.float16 if resolved == "cuda" else torch.float32
        started = time.time()
        _EMBEDDER = SentenceTransformer(
            EMBEDDING_MODEL, trust_remote_code=True, device=resolved, model_kwargs={"dtype": dtype}
        )
        print(f"[queries] embedding model loaded on {resolved} in {time.time() - started:.0f}s", flush=True)
        return _EMBEDDER


def embed(texts, device=None):
    """Query-side encoding. ``prompt_name='query'`` is mandatory for this index.

    The catalog was embedded with the ``document`` prompt under the ``retrieval`` task.
    The encoder is asymmetric, so encoding a query with the document prompt lands it in
    the wrong part of the space and relevance collapses — which would look like terrible
    recall at every parameter setting rather than like a wiring mistake.
    """
    vectors = embedder(device).encode(
        inputs=list(texts),
        task="retrieval",
        prompt_name="query",
        normalize_embeddings=True,
        convert_to_numpy=True,
    ).astype(np.float32)
    norms = np.linalg.norm(vectors, axis=1)
    if not np.allclose(norms, 1.0, atol=1e-3):
        raise QueryError(f"embeddings are not unit length (min {norms.min():.4f})")
    return vectors


def load_cache(path=PROBE_CACHE):
    path = Path(path)
    if not path.exists():
        return None
    saved = np.load(path, allow_pickle=True)
    return {
        "vectors": saved["vectors"],
        "queries": [str(text) for text in saved["query_texts"]],
        "product_ids": [str(pid) for pid in saved["product_ids"]] if "product_ids" in saved.files else [],
        "generator_model": str(saved["generator_model"]) if "generator_model" in saved.files else None,
        "path": str(path),
    }


def save_cache(records, vectors, model, path=PROBE_CACHE):
    np.savez_compressed(
        path,
        vectors=vectors,
        query_texts=np.array([record["query"] for record in records], dtype=object),
        product_ids=np.array([record["product_id"] for record in records], dtype=object),
        model_name=EMBEDDING_MODEL,
        generator_model=model,
    )
    return str(path)


def generate(
    count=24,
    batch_size=10,
    model=BEDROCK_MODEL,
    region=BEDROCK_REGION,
    api_key=None,
    examples=EXAMPLES,
    path=PROBE_CACHE,
    device=None,
    progress=None,
):
    """Generate realistic queries for ``count`` products, embed them, and cache them."""
    if not 1 <= count <= 500:
        raise QueryError("[count] must be between 1 and 500")
    frame = pd.read_csv(examples).head(count)
    rows = frame.to_dict("records")
    items = [(index, product_text(row)) for index, row in enumerate(rows)]

    client = bedrock_client(region, api_key)
    if progress:
        progress(f"generating {len(items)} queries with {model} in {region}")
    queries = {}
    for start in range(0, len(items), max(1, batch_size)):
        batch = items[start : start + max(1, batch_size)]
        queries.update(generate_batch(client, model, batch))
        if progress:
            progress(f"generated {len(queries)}/{len(items)}")
    if not queries:
        raise QueryError("Bedrock produced no usable queries")

    # A product the model skipped is dropped rather than backfilled with its own title,
    # which would reintroduce exactly the self-retrieval problem this module exists to fix.
    records = [
        {
            "product_id": str(rows[index].get("product_id")),
            "query": query,
            "product_title": str(rows[index].get("product_title"))[:160],
        }
        for index, query in sorted(queries.items())
    ]
    if progress:
        progress(f"embedding {len(records)} queries query-side with {EMBEDDING_MODEL}")
    vectors = embed([record["query"] for record in records], device)
    saved = save_cache(records, vectors, model, path)
    return {
        "count": len(records),
        "dropped": len(items) - len(records),
        "generator_model": model,
        "region": region,
        "embedding_model": EMBEDDING_MODEL,
        "dims": int(vectors.shape[1]),
        "cache_path": saved,
        "queries": records,
    }


def probes(count, refresh=False, path=PROBE_CACHE, dims=None, **kwargs):
    """Probe vectors from generated queries, generating them if not already cached."""
    cached = None if refresh else load_cache(path)
    if cached is not None and dims and cached["vectors"].shape[1] != dims:
        raise QueryError(
            f"cached generated probes are {cached['vectors'].shape[1]}-dimensional, "
            f"but the field needs {dims}; delete {path} and regenerate"
        )
    if cached is None or len(cached["queries"]) < count:
        needed = max(count, len(cached["queries"]) if cached else 0)
        generate(count=needed, path=path, **kwargs)
        cached = load_cache(path)
    limit = min(count, len(cached["queries"]))
    return [
        {
            "origin": "generated",
            "label": cached["queries"][row],
            "vector": [float(value) for value in cached["vectors"][row]],
        }
        for row in range(limit)
    ]
