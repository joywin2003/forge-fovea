"""Ingest — DUMMY.

Runs as an asyncio task that walks embedding -> indexing -> tuning over roughly
eight seconds, accruing tokens and cost as it goes, so the progress bar has
something honest to show. Real embedding and indexing calls replace the three
stage bodies in `run_job`.
"""

import asyncio
import time
import uuid
from typing import Any

import store
from models import JobCost, JobStatus, Product

# Stage share of the progress bar. Embedding dominates because it is the part
# that actually scales with document count.
STAGES: list[tuple[str, float, float]] = [
    ("embedding", 0.0, 0.60),
    ("indexing", 0.60, 0.85),
    ("tuning", 0.85, 1.00),
]

TOTAL_SECONDS = 8.0
TICKS_PER_STAGE = 12


def _estimate_tokens(document: Product) -> int:
    """~4 characters per token, which is close enough for a cost preview."""
    return max(1, (len(document.title) + len(document.description)) // 4)


def start_job(documents: list[Product], callback_url: str | None) -> JobStatus:
    """Register the job and hand the work to the event loop."""
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    job = JobStatus(job_id=job_id, status="queued", progress=0.0)
    store.jobs[job_id] = job
    asyncio.create_task(run_job(job_id, documents, callback_url))
    return job


async def run_job(job_id: str, documents: list[Product], callback_url: str | None) -> None:
    job = store.jobs[job_id]
    started = time.perf_counter()

    # A row with no title cannot be embedded usefully, so it is counted as a
    # failure rather than silently indexed.
    usable = [d for d in documents if d.title.strip()]
    failed = len(documents) - len(usable)

    tokens = 0
    job.status = "running"
    job.failed = failed

    try:
        for stage, floor, ceiling in STAGES:
            job.stage = stage  # type: ignore[assignment]
            for tick in range(1, TICKS_PER_STAGE + 1):
                await asyncio.sleep(TOTAL_SECONDS / (len(STAGES) * TICKS_PER_STAGE))
                fraction = tick / TICKS_PER_STAGE
                job.progress = round(floor + (ceiling - floor) * fraction, 3)

                if stage == "embedding":
                    # TODO(logic): call the embedding provider in batches here
                    # and count real tokens off the response.
                    done = int(len(usable) * fraction)
                    job.embedded = done
                    tokens = sum(_estimate_tokens(d) for d in usable[:done])
                    job.cost = _cost(tokens)
                elif stage == "indexing":
                    # TODO(logic): bulk index the embedded documents into
                    # Elasticsearch here.
                    pass
                else:
                    # TODO(logic): the backend's parameter tuning and recall
                    # evaluation run here and report back what they settled on.
                    pass

        job.embedded = len(usable)
        tokens = sum(_estimate_tokens(d) for d in usable)
        job.cost = _cost(tokens)
        job.parameters = _tuned_parameters(len(usable))
        job.took_ms = round((time.perf_counter() - started) * 1000)
        job.status = "complete"
        job.stage = None
        job.progress = 1.0

        _commit(job, usable)
    except Exception as exc:  # noqa: BLE001 - a failed job must still report
        job.status = "failed"
        job.stage = None
        job.error = str(exc)
        job.took_ms = round((time.perf_counter() - started) * 1000)

    if callback_url:
        # TODO(logic): POST the finished job to callback_url for external
        # systems. The UI polls instead, so nothing here depends on it.
        pass


def _cost(tokens: int) -> JobCost:
    return JobCost(
        tokens=tokens,
        # 8dp because embedding is cheap enough that 6 rounds a small
        # ingest down to zero.
        usd=round(tokens / 1000 * store.USD_PER_1K_TOKENS, 8),
        model=store.EMBEDDING_MODEL,
        usd_per_1k=store.USD_PER_1K_TOKENS,
    )


def _tuned_parameters(indexed: int) -> dict[str, Any]:
    """Stands in for whatever the backend reports after tuning. Derived from the
    corpus size so the panel reacts to the data rather than showing constants."""
    total = len(store.products) + indexed
    return {
        **store.parameters,
        "knn_num_candidates": min(1000, max(100, total * 2)),
        "evaluated_documents": total,
    }


def _commit(job: JobStatus, documents: list[Product]) -> None:
    """Fold a finished ingest into the index state the admin page reads."""
    by_id = {p.product_id: p for p in store.products}
    for document in documents:
        by_id[document.product_id] = document
    store.products = list(by_id.values())

    if job.cost:
        store.total_cost_usd = round(store.total_cost_usd + job.cost.usd, 8)
    if job.parameters:
        store.parameters = job.parameters
        store.parameters_tuned_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        store.parameters_tuned_from_job = job.job_id
