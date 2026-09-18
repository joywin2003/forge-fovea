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


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)


class SearchResult(BaseModel):
    """One ESCI row plus its score. Deliberately no price, brand or category:
    the index holds product_id, title, description and the embedding only."""

    product_id: str
    title: str
    description: str
    score: float


class SearchResponse(BaseModel):
    query: str
    answer: str
    results: list[SearchResult]
    took_ms: int
    k: int


# --- documents ------------------------------------------------------------


class Product(BaseModel):
    product_id: str
    title: str
    description: str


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
