"""The benchmark suite.

Answers, for this index on this machine: how fast is a query, how much does one
cost, and does retrieval actually find the right product. It measures by issuing
real searches through the same code path `/search` uses — not a separate
reimplementation that could drift from what users get.

**What recall means here, and what it does not.** Ground truth is
self-retrieval: each probe has exactly one product it is known to be about, and
recall@k is the fraction of probes whose own product came back in the top k.
That is a real measurement, but it is not relevance. It says nothing about
whether the other k-1 results were good, and the two probe sets differ sharply
in difficulty:

- ``esci`` probes are the product's *own catalog text*, so the query vector sits
  almost on top of its target. Recall saturates near 1.0 and mostly measures how
  easy the task is. It is the right set for comparing latency between
  configurations and the wrong one for claiming retrieval quality.
- ``generated`` probes are the query a shopper would actually type for that
  product ("dallas cowboys dinner plate"), written by Claude and embedded with
  the query-side prompt. Far harder, far more meaningful, and there are only six
  of them — so treat the recall number as indicative, not precise.

Every probe's own row goes in the SQLite query log tagged with the run id, so a
run's summary is an aggregate over the log rather than a second copy of the
numbers kept somewhere else.
"""

import json
import statistics
import time
from pathlib import Path
from typing import Any

import db
import store
from models import (
    BenchmarkProbe,
    BenchmarkRun,
    BenchmarkRunRequest,
    BenchmarkSummary,
    CostReport,
    LatencyPercentiles,
    ProbeHit,
)
from services import elastic
from services.embedding import embed_queries, estimate_tokens

HERE = Path(__file__).resolve().parents[1] / "optimizer"
GENERATED = HERE / "generated_probes.npz"
ESCI_VECTORS = HERE / "vendor" / "indexed_query_embeddings.npz"
ESCI_EXAMPLES = HERE / "vendor" / "benchmark_examples.csv"

PROBE_SOURCES = ("generated", "esci", "custom")


class BenchmarkError(Exception):
    """A caller-correctable problem with the benchmark request."""


# --- probes ---------------------------------------------------------------


def load_probes(source: str, count: int, queries: list[str] | None) -> list[tuple[str, str | None]]:
    """(query text, expected product id) pairs. The id is None when the probe
    has no ground truth, which makes recall unmeasurable rather than zero."""
    if source == "custom":
        if not queries:
            raise BenchmarkError("probe_source 'custom' needs a non-empty queries list")
        # No ground truth: nobody said which product these should return.
        return [(query, None) for query in queries[:count]]

    if source == "generated":
        import numpy as np

        if not GENERATED.exists():
            raise BenchmarkError(
                f"no generated probes at {GENERATED.name}; POST /optimizer/queries/generate first"
            )
        data = np.load(GENERATED, allow_pickle=True)
        texts = [str(text) for text in data["query_texts"]]
        ids = [str(pid) for pid in data["product_ids"]]
        return list(zip(texts, ids))[:count]

    if source == "esci":
        import pandas as pd

        if not ESCI_EXAMPLES.exists():
            raise BenchmarkError(f"no ESCI examples at {ESCI_EXAMPLES.name}")
        frame = pd.read_csv(ESCI_EXAMPLES, dtype=str, keep_default_na=False)
        pairs = list(zip(frame["query_text"].tolist(), frame["product_id"].tolist()))
        return pairs[:count]

    raise BenchmarkError(f"probe_source must be one of {PROBE_SOURCES}")


# --- statistics -----------------------------------------------------------


def percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank percentile. Not interpolated: these are measured latencies,
    and reporting a value no request actually took would be worse than the
    rounding this loses."""
    if not values:
        return 0.0
    ordered = sorted(values)
    position = min(int(len(ordered) * fraction), len(ordered) - 1)
    return round(ordered[position], 3)


def _percentiles(values: list[float]) -> LatencyPercentiles:
    return LatencyPercentiles(
        min=round(min(values), 3) if values else 0.0,
        mean=round(statistics.mean(values), 3) if values else 0.0,
        p50=percentile(values, 0.50),
        p90=percentile(values, 0.90),
        p95=percentile(values, 0.95),
        p99=percentile(values, 0.99),
        max=round(max(values), 3) if values else 0.0,
        stdev=round(statistics.stdev(values), 3) if len(values) > 1 else 0.0,
    )


# --- the run --------------------------------------------------------------


def run_benchmark(request: BenchmarkRunRequest) -> list[BenchmarkRun]:
    """One run per requested mode, measured back to back.

    Back to back and single-threaded on purpose: latency is half of what is being
    measured, and two concurrent runs would each be measuring the load the other
    one is putting on a single-node cluster.
    """
    index = request.index or elastic.default_index()
    probes = load_probes(request.probe_source, request.probe_count, request.queries)
    if not probes:
        raise BenchmarkError("no probes to measure")

    texts = [text for text, _ in probes]
    # Embedded once for the whole run, outside the timed section. Embedding cost
    # is reported per query, but re-encoding the same probe on every repeat would
    # measure the encoder rather than the index.
    needs_vectors = any(mode != "bm25" for mode in request.modes)
    vectors: list[list[float]] = []
    embed_total_ms = 0.0
    if needs_vectors:
        vectors, embed_total_ms = embed_queries(texts)
        if len(vectors) != len(texts):
            raise BenchmarkError("embedding returned fewer vectors than probes")

    embed_ms_each = round(embed_total_ms / len(texts), 3) if texts else 0.0
    runs: list[BenchmarkRun] = []

    for mode in request.modes:
        runs.append(
            _run_one_mode(
                mode=mode,
                index=index,
                probes=probes,
                vectors=vectors if mode != "bm25" else [],
                embed_ms_each=embed_ms_each,
                request=request,
            )
        )
    return runs


def _run_one_mode(mode: str, index: str, probes: list[tuple[str, str | None]],
                  vectors: list[list[float]], embed_ms_each: float,
                  request: BenchmarkRunRequest) -> BenchmarkRun:
    run_id = db.new_run_id()
    started_at = db.now()
    k = request.k
    num_candidates = max(request.num_candidates, k)

    bodies = [
        elastic.body_for(
            mode, text, vectors[position] if vectors else None, k, num_candidates,
            request.rank_constant,
        )
        for position, (text, _) in enumerate(probes)
    ]

    # Warmup is discarded. The first search against a DiskBBQ segment pays page
    # cache misses that no steady-state request pays, and including it would make
    # every configuration look worse than it is by an amount that depends on run
    # order rather than on the configuration.
    for _ in range(request.warmup):
        for body in bodies:
            try:
                elastic.run_search(index, body)
            except elastic.SearchError:
                pass  # a failing warmup will fail again where it is recorded

    rows: list[dict[str, Any]] = []
    probe_results: list[BenchmarkProbe] = []
    latencies: list[float] = []
    tooks: list[float] = []
    wall_started = time.perf_counter()

    for position, (text, expected) in enumerate(probes):
        probe_latencies: list[float] = []
        probe_tooks: list[float] = []
        hits: list[dict] = []
        error: str | None = None

        for _ in range(request.repeats):
            try:
                hits, took, latency = elastic.timed_search(index, bodies[position])
            except elastic.SearchError as failure:
                error = str(failure)
                break
            probe_latencies.append(latency)
            probe_tooks.append(float(took))

        tokens = estimate_tokens(text)
        cost_usd = round(tokens / 1000 * store.USD_PER_1K_TOKENS, 10)

        if error is not None:
            rows.append({
                "run_id": run_id, "kind": "benchmark", "query": text, "index_name": index,
                "mode": mode, "probe_source": request.probe_source, "k": k, "num_candidates": num_candidates, "hit_count": 0,
                "latency_ms": 0.0, "embed_ms": embed_ms_each, "embed_tokens": tokens,
                "cost_usd": cost_usd, "expected_product_id": expected, "error": error,
            })
            probe_results.append(BenchmarkProbe(
                query=text, expected_product_id=expected, hits=[], rank=None,
                found=False, latency_ms=0.0, es_took_ms=0.0, cost_usd=cost_usd, error=error,
            ))
            continue

        # The median of the repeats, not the mean: one GC pause or background
        # merge should not move a probe's reported latency.
        latency = round(statistics.median(probe_latencies), 3)
        took_ms = round(statistics.median(probe_tooks), 3)
        latencies.append(latency)
        tooks.append(took_ms)

        ids = [
            str(hit.get("_source", {}).get("product_id") or hit.get("_id") or "")
            for hit in hits
        ]
        rank = ids.index(expected) + 1 if expected and expected in ids else None

        rows.append({
            "run_id": run_id, "kind": "benchmark", "query": text, "index_name": index,
            "mode": mode, "probe_source": request.probe_source, "k": k, "num_candidates": num_candidates, "hit_count": len(ids),
            "latency_ms": latency, "embed_ms": embed_ms_each, "es_took_ms": took_ms,
            "embed_tokens": tokens, "cost_usd": cost_usd, "expected_product_id": expected,
            # Unmeasurable rather than zero when a probe has no ground truth:
            # AVG() in SQL skips NULL, so a custom run reports no recall instead
            # of a misleading 0.0.
            "recall_at_k": None if expected is None else (1.0 if rank else 0.0),
            "reciprocal_rank": None if expected is None else (1.0 / rank if rank else 0.0),
            "top_product_ids": ids,
        })

        probe_results.append(BenchmarkProbe(
            query=text,
            expected_product_id=expected,
            hits=[_probe_hit(hit, position + 1, expected) for position, hit in enumerate(hits)],
            rank=rank,
            found=rank is not None,
            latency_ms=latency,
            es_took_ms=took_ms,
            cost_usd=cost_usd,
        ))

    wall_seconds = time.perf_counter() - wall_started
    db.log_queries(rows)

    measured = [row for row in rows if row.get("error") is None]
    scored = [row for row in measured if row.get("recall_at_k") is not None]

    summary = BenchmarkSummary(
        queries=len(rows),
        measured=len(measured),
        failures=len(rows) - len(measured),
        latency_ms=_percentiles(latencies),
        es_took_ms=_percentiles(tooks),
        # Sequential throughput: this is one client issuing one query at a time,
        # so it is a latency reciprocal, not a capacity figure for the cluster.
        throughput_qps=round(len(measured) / wall_seconds, 2) if wall_seconds > 0 else 0.0,
        recall_at_k=round(statistics.mean(row["recall_at_k"] for row in scored), 4) if scored else None,
        mrr=round(statistics.mean(row["reciprocal_rank"] for row in scored), 4) if scored else None,
        mean_hits=round(statistics.mean([row["hit_count"] for row in measured]), 2) if measured else 0.0,
        scored_queries=len(scored),
    )

    return BenchmarkRun(
        run_id=run_id,
        started_at=started_at,
        finished_at=db.now(),
        index=index,
        mode=mode,
        k=k,
        num_candidates=num_candidates,
        probe_source=request.probe_source,
        repeats=request.repeats,
        warmup=request.warmup,
        embedding_model=store.EMBEDDING_MODEL,
        wall_seconds=round(wall_seconds, 2),
        summary=summary,
        cost=_cost_report(rows, len(measured)),
        probes=probe_results if request.include_probes else [],
        ground_truth="self-retrieval: one known product per probe, not ESCI relevance judgements",
    )


def _probe_hit(hit: dict, rank: int, expected: str | None) -> ProbeHit:
    source = hit.get("_source", {})
    product_id = str(source.get("product_id") or hit.get("_id") or "")
    title, _ = elastic.split_text(str(source.get(elastic.TEXT_FIELD, "")))
    return ProbeHit(
        rank=rank,
        product_id=product_id,
        title=title,
        score=round(float(hit.get("_score") or 0.0), 6),
        is_expected=bool(expected) and product_id == expected,
    )


def _cost_report(rows: list[dict], measured: int) -> CostReport:
    """What the measured queries would cost at the hosted embedding rate.

    Local inference is free, so this is a comparison figure rather than a bill —
    named `priced_*` throughout for that reason. It is the number to put beside a
    managed vector service's per-query price.
    """
    tokens = sum(row.get("embed_tokens") or 0 for row in rows)
    total = sum(row.get("cost_usd") or 0.0 for row in rows)
    per_query = total / len(rows) if rows else 0.0
    return CostReport(
        priced_total_usd=round(total, 10),
        priced_per_query_usd=round(per_query, 10),
        priced_per_1k_queries_usd=round(per_query * 1000, 8),
        embed_tokens=tokens,
        usd_per_1k_tokens=store.USD_PER_1K_TOKENS,
        model=store.EMBEDDING_MODEL,
        basis="local inference priced at the hosted rate; actual local spend is $0",
        measured_queries=measured,
    )


# --- history --------------------------------------------------------------


def run_from_log(run_id: str, include_probes: bool = True,
                 hydrate_titles: bool = True) -> BenchmarkRun | None:
    """Rebuild a past run from its rows in the query log.

    The log is the only copy of a run, so this is what makes history work across
    restarts. Product titles are not stored per row — only ids are — so they are
    fetched back from Elasticsearch on demand with one `_mget`, and a run whose
    documents have since been deleted renders with ids and no titles rather than
    failing.
    """
    rows = db.rows_for_run(run_id)
    if not rows:
        return None

    first = rows[0]
    measured = [row for row in rows if not row.get("error")]
    scored = [row for row in measured if row.get("recall_at_k") is not None]
    latencies = [row["latency_ms"] for row in measured]
    tooks = [row["es_took_ms"] for row in measured if row.get("es_took_ms") is not None]

    titles: dict[str, str] = {}
    probes: list[BenchmarkProbe] = []
    if include_probes:
        if hydrate_titles:
            wanted = {
                product_id
                for row in rows
                for product_id in json.loads(row.get("top_product_ids") or "[]")
            }
            titles = _titles_for(first["index_name"], sorted(wanted))
        for row in rows:
            ids = json.loads(row.get("top_product_ids") or "[]")
            expected = row.get("expected_product_id")
            rank = ids.index(expected) + 1 if expected and expected in ids else None
            probes.append(BenchmarkProbe(
                query=row["query"],
                expected_product_id=expected,
                hits=[
                    ProbeHit(
                        rank=position + 1,
                        product_id=product_id,
                        title=titles.get(product_id, ""),
                        # Per-hit scores are not logged; only the ordering is,
                        # which is what recall and MRR are computed from.
                        score=0.0,
                        is_expected=bool(expected) and product_id == expected,
                    )
                    for position, product_id in enumerate(ids)
                ],
                rank=rank,
                found=rank is not None,
                latency_ms=row["latency_ms"],
                es_took_ms=row.get("es_took_ms") or 0.0,
                cost_usd=row.get("cost_usd") or 0.0,
                error=row.get("error"),
            ))

    return BenchmarkRun(
        run_id=run_id,
        started_at=min(row["ts"] for row in rows),
        finished_at=max(row["ts"] for row in rows),
        index=first["index_name"],
        mode=first["mode"],
        k=first["k"],
        num_candidates=first.get("num_candidates") or 0,
        probe_source=first.get("probe_source") or "unknown",
        repeats=0,
        warmup=0,
        embedding_model=store.EMBEDDING_MODEL,
        wall_seconds=0.0,
        summary=BenchmarkSummary(
            queries=len(rows),
            measured=len(measured),
            failures=len(rows) - len(measured),
            latency_ms=_percentiles(latencies),
            es_took_ms=_percentiles(tooks),
            # Not recoverable from the log: wall-clock time for the run is not a
            # per-row property, and deriving it from timestamps would count the
            # warmup and the embedding as query time.
            throughput_qps=0.0,
            recall_at_k=round(statistics.mean(row["recall_at_k"] for row in scored), 4) if scored else None,
            mrr=round(statistics.mean(row["reciprocal_rank"] for row in scored), 4) if scored else None,
            mean_hits=round(statistics.mean([row["hit_count"] for row in measured]), 2) if measured else 0.0,
            scored_queries=len(scored),
        ),
        cost=_cost_report(rows, len(measured)),
        probes=probes,
        ground_truth="self-retrieval: one known product per probe, not ESCI relevance judgements",
    )


def _titles_for(index: str, product_ids: list[str]) -> dict[str, str]:
    """Titles for a set of document ids, or an empty map if the cluster cannot
    answer. Cosmetic data: never worth failing a history read for."""
    if not product_ids:
        return {}
    try:
        response = elastic.request(
            "POST",
            f"/{index}/_mget",
            {"docs": [{"_id": product_id, "_source": [elastic.TEXT_FIELD]} for product_id in product_ids]},
        )
    except elastic.SearchError:
        return {}
    titles = {}
    for document in response.get("docs", []):
        if not document.get("found"):
            continue
        text = str(document.get("_source", {}).get(elastic.TEXT_FIELD, ""))
        titles[str(document["_id"])] = elastic.split_text(text)[0]
    return titles


def history(limit: int = 20) -> list[BenchmarkRun]:
    """Past runs, newest first, without their per-probe detail or title lookups —
    this backs a list view, and hydrating every run's titles would be dozens of
    cluster calls to render a table."""
    runs = []
    for run_id in db.run_ids(limit):
        run = run_from_log(run_id, include_probes=False, hydrate_titles=False)
        if run is not None:
            runs.append(run)
    return runs
