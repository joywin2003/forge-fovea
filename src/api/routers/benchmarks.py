"""Benchmark and cost routes. Admin only.

`POST /benchmarks/run` issues real searches against the real index and can take
minutes; everything else reads the SQLite query log and answers immediately.
"""

from fastapi import APIRouter, HTTPException, Query, status

import db
from deps import RequireAdmin
from models import (
    BenchmarkRun,
    BenchmarkRunRequest,
    BenchmarkRunsResponse,
    CostStorageReport,
    IndexStorage,
    RecentQuery,
    TrafficStats,
)
from services import benchmarks, elastic
from services.embedding import EmbeddingError, model_state

router = APIRouter(prefix="/benchmarks", tags=["benchmarks"])


def _traffic(where: str, params: tuple = ()) -> TrafficStats:
    summary = db.summarize(where, params)
    queries = summary.get("queries") or 0
    return TrafficStats(
        queries=queries,
        mean_latency_ms=_round(summary.get("mean_latency_ms")),
        p95_latency_ms=_round(summary.get("p95")),
        mean_took_ms=_round(summary.get("mean_took_ms")),
        mean_embed_ms=_round(summary.get("mean_embed_ms")),
        priced_total_usd=round(summary.get("total_cost_usd") or 0.0, 10),
        priced_per_query_usd=(
            round(summary["mean_cost_usd"], 10) if summary.get("mean_cost_usd") else None
        ),
        embed_tokens=int(summary.get("total_tokens") or 0),
        first_ts=summary.get("first_ts"),
        last_ts=summary.get("last_ts"),
    )


def _round(value, digits: int = 3):
    return None if value is None else round(value, digits)


@router.get("", response_model=BenchmarkRunsResponse, summary="Past benchmark runs, newest first")
def list_runs(_role: RequireAdmin, limit: int = Query(20, ge=1, le=100)) -> BenchmarkRunsResponse:
    """Rebuilt from the query log, so history survives a restart. Per-probe
    detail is omitted here — fetch a single run for that."""
    return BenchmarkRunsResponse(runs=benchmarks.history(limit))


@router.post("/run", response_model=BenchmarkRunsResponse,
             summary="Measure the live index: latency, recall@k, MRR, cost per query")
def run(body: BenchmarkRunRequest | None, _role: RequireAdmin) -> BenchmarkRunsResponse:
    """Issues `probes x repeats x modes` real searches, plus warmup.

    A sync def, so FastAPI runs it on a worker thread: this blocks on HTTP to
    Elasticsearch for as long as the run takes, and on the event loop it would
    stall every other request for the duration.
    """
    body = body or BenchmarkRunRequest()
    try:
        return BenchmarkRunsResponse(runs=benchmarks.run_benchmark(body))
    except benchmarks.BenchmarkError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from error
    except EmbeddingError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    except elastic.SearchError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error


@router.get("/costs", response_model=CostStorageReport,
            summary="Index storage, query cost and encoder state")
def costs(_role: RequireAdmin, index: str | None = Query(None)) -> CostStorageReport:
    target = index or elastic.default_index()
    try:
        stats = elastic.index_stats(target)
        cluster = elastic.cluster_info()
    except elastic.SearchError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error

    documents = stats["documents"]
    return CostStorageReport(
        storage=IndexStorage(
            **stats,
            bytes_per_document=round(stats["size_bytes"] / documents, 1) if documents else 0.0,
        ),
        # Live searches and benchmark probes are reported apart: a benchmark run
        # is thousands of queries and would otherwise drown real traffic in the
        # averages.
        traffic=_traffic("WHERE run_id IS NULL"),
        benchmark_traffic=_traffic("WHERE run_id IS NOT NULL"),
        log_size_bytes=db.storage_bytes(),
        embedding=model_state(),
        cluster=cluster,
    )


@router.get("/queries", response_model=list[RecentQuery], summary="Recent live searches")
def recent(_role: RequireAdmin, limit: int = Query(20, ge=1, le=200)) -> list[RecentQuery]:
    return [RecentQuery(**{field: row.get(field) for field in RecentQuery.model_fields})
            for row in db.recent_searches(limit)]


@router.get("/{run_id}", response_model=BenchmarkRun, summary="One run, with its per-probe results")
def get_run(run_id: str, _role: RequireAdmin) -> BenchmarkRun:
    run = benchmarks.run_from_log(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown run: {run_id}")
    return run
