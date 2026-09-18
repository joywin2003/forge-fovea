r"""Measuring one configuration: recall@k against exact ground truth, plus latency.

This mirrors ``tuner.measure`` but builds the request with :func:`space.knn_body`, so
the ``visit_policy`` budget knob is actually exercised (see that function's note on
``visit_percentage: 0``). Everything expensive -- probe collection and the exhaustive
ground-truth scan -- is reused from ``results/tuner.py`` unchanged.

Recall is reported as a mean and as low quantiles. Watch ``recall_p10``: a mean of
0.96 with a p10 of 0.70 means a tenth of queries get a visibly worse result page,
and optimizing the mean alone will happily choose that.
"""

import statistics
import time

from .engine import TuneError, index_path, percentile
from .space import knn_body


def measure(client, profile, config, probes, truth, k, repeats=3, warmup=1):
    """Recall and server latency for one configuration over every probe query."""
    path = f"{index_path(profile['index'])}/_search"
    recalls, took, wall = [], [], []
    for probe, expected in zip(probes, truth):
        body = knn_body(profile, config, probe["vector"], k)
        for iteration in range(warmup + repeats):
            start = time.perf_counter()
            result = client.request("POST", path, body)
            elapsed = (time.perf_counter() - start) * 1000
            if result.get("timed_out"):
                raise TuneError("a search timed out; the measurement would be meaningless")
            if iteration < warmup:
                continue
            took.append(float(result["took"]))
            wall.append(elapsed)
        returned = {hit["_id"] for hit in result["hits"]["hits"]}
        recalls.append(len(returned & expected["ids"]) / k)
    if not took:
        raise TuneError("no measurement was taken; check probe_queries and repeats")
    return {
        "config": dict(config),
        "recall_mean": round(statistics.fmean(recalls), 4),
        "recall_p10": round(percentile(recalls, 0.10), 4),
        "recall_min": round(min(recalls), 4),
        "took_mean_ms": round(statistics.fmean(took), 3),
        "took_p90_ms": percentile(took, 0.90),
        "took_stdev_ms": round(statistics.stdev(took), 3) if len(took) > 1 else 0.0,
        "client_p50_ms": percentile(wall, 0.50),
        "samples": len(took),
    }


def searches_per_config(probe_count, repeats, warmup):
    return probe_count * (repeats + warmup)
