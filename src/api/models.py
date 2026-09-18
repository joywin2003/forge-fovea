"""Request and response schemas.

These are the contract the frontend mirrors by hand in `web/src/lib/types.ts`.
Handlers return dummy data today, but every shape here is the real one.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["admin", "customer"]
JobState = Literal["queued", "running", "complete", "failed"]
JobStage = Literal["embedding", "indexing", "tuning"]


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str


# --- search ---------------------------------------------------------------


RetrievalMode = Literal["hybrid", "knn", "bm25"]
ProbeSource = Literal["generated", "esci", "custom"]


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    # Hybrid is the product default; the other two exist so the admin surface can
    # measure what each half of it contributes.
    mode: RetrievalMode = "hybrid"


class SearchResult(BaseModel):
    """One ESCI row plus its score. Deliberately no price, brand or category:
    the index stores product_id, the joined product text and the embedding only,
    so title and description are the two halves of that text."""

    product_id: str
    title: str
    description: str
    score: float


class RetrievalDetail(BaseModel):
    """What answering this query actually cost. Rendered under the results and
    aggregated into the admin cost panel; also the reason `/search` is worth
    logging at all."""

    mode: RetrievalMode
    index: str
    num_candidates: int
    # Elasticsearch's own time, then ours. The gap between es_took_ms and the
    # response's took_ms is transport plus embedding.
    es_took_ms: float
    embed_ms: float
    embed_tokens: int
    cost_usd: float
    # True when the vector came from the saved probe cache instead of the model,
    # which makes embed_ms look unrepresentatively fast.
    cached_vector: bool
    embedding_model: str


class SearchResponse(BaseModel):
    query: str
    answer: str
    results: list[SearchResult]
    took_ms: int
    k: int
    retrieval: RetrievalDetail | None = None


# --- documents ------------------------------------------------------------


class Product(BaseModel):
    product_id: str
    title: str
    description: str


class AssistRequest(BaseModel):
    query: str
    mode: RetrievalMode = "hybrid"


class AssistProduct(BaseModel):
    product_id: str
    title: str
    # Computed from the ASIN, not retrieved. ESCI is a 2022 snapshot, so a
    # resolvable URL is not evidence the listing is still live.
    url: str
    # One selling line, grounded in the indexed text. Empty when the model
    # omitted this product from its reply.
    pitch: str = ""


class AssistResponse(BaseModel):
    query: str
    explanation: str
    products: list[AssistProduct]
    # None unless the model picked a product that was actually returned.
    best_product_id: str | None = None
    best_reason: str = ""
    took_ms: int


class DocumentsResponse(BaseModel):
    """What is currently indexed."""

    count: int
    sample: list[Product]
    embedding_model: str
    dims: int
    total_cost_usd: float


class IngestRequest(BaseModel):
    documents: list[Product] = Field(min_length=1)
    # Additive, for an external system that wants notifying when a long ingest
    # finishes. The UI polls instead and ignores this.
    callback_url: str | None = None


class IngestAccepted(BaseModel):
    job_id: str
    status: JobState


class JobCost(BaseModel):
    tokens: int
    usd: float
    model: str
    usd_per_1k: float


class JobStatus(BaseModel):
    job_id: str
    status: JobState
    stage: JobStage | None = None
    progress: float = 0.0
    embedded: int = 0
    failed: int = 0
    took_ms: int | None = None
    cost: JobCost | None = None
    # Whatever the backend settled on during tuning. Read-only to the UI.
    parameters: dict[str, Any] | None = None
    error: str | None = None


class ParametersResponse(BaseModel):
    """Current tuned state, so the admin page can render the panel on load
    without holding a job id. Overlaps JobStatus.parameters on purpose."""

    parameters: dict[str, Any]
    tuned_at: str | None = None
    tuned_from_job: str | None = None


# --- settings -------------------------------------------------------------


class Settings(BaseModel):
    k: int
    embedding_model: str
    dims: int
    index: str


class SettingsUpdate(BaseModel):
    """Only K is ours to set. The model, dims and index follow from how the
    backend indexed the data, so they are reported rather than configured."""

    k: int = Field(ge=1, le=50)


# --- benchmarks -----------------------------------------------------------


class LatencyPercentiles(BaseModel):
    min: float
    mean: float
    p50: float
    p90: float
    p95: float
    p99: float
    max: float
    stdev: float


class ProbeHit(BaseModel):
    """One retrieved product. `is_expected` marks the probe's ground-truth
    product, which is what makes a results list readable as pass or fail."""

    rank: int
    product_id: str
    title: str
    score: float
    is_expected: bool


class BenchmarkProbe(BaseModel):
    query: str
    expected_product_id: str | None
    hits: list[ProbeHit]
    # Rank of the expected product, or None if it never appeared in the top k.
    rank: int | None
    found: bool
    latency_ms: float
    es_took_ms: float
    cost_usd: float
    error: str | None = None


class CostReport(BaseModel):
    """Embedding cost. `priced_` rather than `spent_` throughout because
    inference is local: this is what the same tokens would cost at the hosted
    rate, which is the figure worth comparing against a managed service."""

    priced_total_usd: float
    priced_per_query_usd: float
    priced_per_1k_queries_usd: float
    embed_tokens: int
    usd_per_1k_tokens: float
    model: str
    basis: str
    measured_queries: int


class BenchmarkSummary(BaseModel):
    queries: int
    measured: int
    failures: int
    latency_ms: LatencyPercentiles
    es_took_ms: LatencyPercentiles
    throughput_qps: float
    # None when no probe had ground truth — unmeasurable, which is not zero.
    recall_at_k: float | None
    mrr: float | None
    mean_hits: float
    scored_queries: int


class BenchmarkRun(BaseModel):
    run_id: str
    started_at: str
    finished_at: str
    index: str
    mode: RetrievalMode
    k: int
    num_candidates: int
    probe_source: str
    repeats: int
    warmup: int
    embedding_model: str
    wall_seconds: float
    summary: BenchmarkSummary
    cost: CostReport
    probes: list[BenchmarkProbe]
    # Stated on every run so the recall number is never read as relevance.
    ground_truth: str


class BenchmarkRunRequest(BaseModel):
    """Body of `POST /benchmarks/run`.

    Defaults are the small, fast configuration: the six generated shopper
    queries, three repeats each, hybrid only. That is a run you can trigger from
    the UI and watch finish.
    """

    probe_source: ProbeSource = "generated"
    probe_count: int = Field(6, ge=1, le=200)
    queries: list[str] | None = Field(
        None, description="Probe queries for probe_source='custom'; no ground truth, so no recall"
    )
    modes: list[RetrievalMode] = Field(
        default_factory=lambda: ["hybrid"],
        min_length=1,
        max_length=3,
        description="One run per mode, measured back to back. Pass all three to compare them.",
    )
    k: int = Field(10, ge=1, le=100)
    num_candidates: int = Field(200, ge=1, le=10000)
    rank_constant: int = Field(60, ge=1, le=1000)
    repeats: int = Field(3, ge=1, le=50, description="Timed iterations per probe; the median is kept")
    warmup: int = Field(1, ge=0, le=20, description="Discarded iterations, to exclude cold page cache")
    index: str | None = None
    include_probes: bool = True


class BenchmarkRunsResponse(BaseModel):
    runs: list[BenchmarkRun]


class IndexStorage(BaseModel):
    index: str
    documents: int
    deleted: int
    size_bytes: int
    bytes_per_document: float


class TrafficStats(BaseModel):
    """Aggregates over live searches in the query log — real traffic, not probes."""

    queries: int
    mean_latency_ms: float | None
    p95_latency_ms: float | None
    mean_took_ms: float | None
    mean_embed_ms: float | None
    priced_total_usd: float
    priced_per_query_usd: float | None
    embed_tokens: int
    first_ts: str | None
    last_ts: str | None


class CostStorageReport(BaseModel):
    """The admin cost panel: what the index occupies, what traffic has cost, and
    whether the encoder is warm."""

    storage: IndexStorage
    traffic: TrafficStats
    benchmark_traffic: TrafficStats
    log_size_bytes: int
    embedding: dict[str, Any]
    cluster: dict[str, Any]


class RecentQuery(BaseModel):
    ts: str
    query: str
    mode: str
    k: int
    hit_count: int
    latency_ms: float
    es_took_ms: float | None
    embed_ms: float | None
    cost_usd: float | None
    error: str | None = None
