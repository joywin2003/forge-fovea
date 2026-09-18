r"""Recall-targeted kNN parameter tuning for an existing Elasticsearch vector index.

Given an index, this introspects the ``dense_vector`` mapping and segment geometry,
collects probe query vectors, establishes exact brute-force top-k ground truth, then
searches the parameter space (``num_candidates``, ``visit_percentage`` / ``visit_policy``,
``rescore_vector.oversample``) for the cheapest configuration that still reaches a
target recall@k.

Read-only: no index, mapping, or document is created or modified. Ground truth is the
exact nearest neighbours computed by a full ``script_score`` scan, so "recall" here is
true ANN recall against exhaustive search, not label-based relevance. Latency is the
server-reported ``took``; client wall time is reported alongside but not optimized,
since it includes connection behavior this module does not control.

Serve over HTTP with ``tune_service.py``; this module is the engine and is importable.
"""

import hashlib
import json
import math
import re
import statistics
import time
from pathlib import Path

from .kibana_benchmark import index_path

FIELD_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")
CACHE_DIR = Path(__file__).with_name("ground_truth_cache")
QUERY_CACHE = Path(__file__).with_name("indexed_query_embeddings.npz")

# Index option types that store a lossy vector representation, so reranking the
# approximate candidates against the raw vectors can recover recall.
QUANTIZED = ("bbq_", "int8_", "int4_")
# Index option types that expose the DiskBBQ exploration budget.
IVF = ("bbq_disk",)

NUM_CANDIDATE_LADDER = (25, 50, 100, 200, 400, 800, 1600, 3200)
VISIT_LADDER = (0.2, 0.3, 0.45, 0.65, 0.85, 1.0, 1.5, 2.0)
OVERSAMPLE_LADDER = (1.0, 1.5, 2.0, 3.0, 5.0)

SIMILARITY_SCRIPTS = {
    "cosine": "cosineSimilarity(params.qv, '{field}') + 1.0",
    "dot_product": "double d = dotProduct(params.qv, '{field}'); return d < 0 ? 1 / (1 - d) : d + 1;",
    "max_inner_product": "double d = dotProduct(params.qv, '{field}'); return d < 0 ? 1 / (1 - d) : d + 1;",
    "l2_norm": "1 / (1 + l2norm(params.qv, '{field}'))",
}


class TuneError(Exception):
    """A caller-correctable problem: unknown index, unsupported field, bad request."""


def validate_field(field):
    if not field or not FIELD_NAME.fullmatch(field):
        raise TuneError(f"[{field}] is not a valid field name")
    return field


def profile_index(client, index, field=None):
    """Describe the target: vector field properties, document count, segment geometry."""
    path = index_path(index)
    mappings = client.request("GET", f"{path}/_mapping")
    if index not in mappings:
        # An alias or datastream resolves to a differently named concrete index.
        if len(mappings) != 1:
            raise TuneError(f"[{index}] did not resolve to a single concrete index")
        index = next(iter(mappings))
    properties = mappings[index].get("mappings", {}).get("properties", {})
    vectors = {name: body for name, body in properties.items() if body.get("type") == "dense_vector"}
    if not vectors:
        raise TuneError(f"[{index}] has no top-level dense_vector field to tune")
    if field is None:
        if len(vectors) > 1:
            raise TuneError(f"[{index}] has several dense_vector fields {sorted(vectors)}; name one with [field]")
        field = next(iter(vectors))
    elif field not in vectors:
        raise TuneError(f"[{field}] is not a top-level dense_vector field on [{index}]")
    validate_field(field)

    mapping = vectors[field]
    options = mapping.get("index_options") or {}
    index_type = options.get("type", "hnsw" if mapping.get("index", True) else "none")
    similarity = mapping.get("similarity", "cosine")
    if similarity not in SIMILARITY_SCRIPTS:
        raise TuneError(f"similarity [{similarity}] cannot be scored exactly by this tuner")

    stats = client.request("GET", f"{path}/_stats/docs,store")
    primaries = stats["_all"]["primaries"]
    segments = client.request("GET", f"{path}/_segments")
    sizes = [
        segment["num_docs"]
        for shard in segments["indices"][index]["shards"].values()
        for replica in shard
        if replica["routing"]["primary"]
        for segment in replica["segments"].values()
    ]

    return {
        "index": index,
        "field": field,
        "dims": mapping.get("dims"),
        "element_type": mapping.get("element_type", "float"),
        "similarity": similarity,
        "index_type": index_type,
        "quantized": index_type.startswith(QUANTIZED),
        "ivf": index_type.startswith(IVF),
        "mapping_index_options": options,
        "doc_count": primaries["docs"]["count"],
        "store_size_bytes": primaries["store"]["size_in_bytes"],
        "segment_count": len(sizes),
        "segment_docs": sorted(sizes, reverse=True),
        "largest_segment_share": round(max(sizes) / sum(sizes), 4) if sizes else None,
    }


def cached_probes(profile, count, cache=QUERY_CACHE):
    """Probe vectors from the saved ESCI query-embedding cache, when it fits the field."""
    if not Path(cache).exists():
        return None
    try:
        import numpy as np
    except ImportError:
        return None
    saved = np.load(cache, allow_pickle=True)
    if "vectors" not in saved.files:
        return None
    vectors = saved["vectors"]
    if vectors.ndim != 2 or (profile["dims"] and vectors.shape[1] != profile["dims"]):
        return None
    texts = saved["query_texts"] if "query_texts" in saved.files else []
    limit = min(count, vectors.shape[0])
    return [
        {
            "origin": "query_cache",
            "label": str(texts[row]) if row < len(texts) else f"row {row}",
            "vector": [float(value) for value in vectors[row]],
        }
        for row in range(limit)
    ]


def harvested_probes(client, profile, count, seed):
    """Probe vectors read back from randomly chosen documents in the index itself.

    A document's own vector is a realistic in-distribution query and needs no
    embedding model, but it is an easier query than a real user's, so recall measured
    this way runs optimistic. Supply real query vectors when you have them.
    """
    body = {
        "size": count,
        "_source": [profile["field"]],
        "track_total_hits": False,
        "query": {
            "function_score": {
                "query": {"exists": {"field": profile["field"]}},
                "random_score": {"seed": seed, "field": "_seq_no"},
            }
        },
    }
    hits = client.request("POST", f"{index_path(profile['index'])}/_search", body)["hits"]["hits"]
    probes = []
    for hit in hits:
        vector = hit.get("_source", {}).get(profile["field"])
        if isinstance(vector, list) and vector:
            probes.append({"origin": "harvested", "label": hit["_id"], "vector": [float(value) for value in vector]})
    return probes


def collect_probes(client, profile, count, seed, supplied=None, use_cache=True):
    if supplied:
        for vector in supplied:
            if not isinstance(vector, list) or (profile["dims"] and len(vector) != profile["dims"]):
                raise TuneError(f"every supplied query vector must be a list of {profile['dims']} numbers")
        return [
            {"origin": "supplied", "label": f"supplied {row}", "vector": [float(value) for value in vector]}
            for row, vector in enumerate(supplied[:count])
        ]
    probes = cached_probes(profile, count) if use_cache else None
    if probes:
        return probes
    probes = harvested_probes(client, profile, count, seed)
    if not probes:
        raise TuneError(f"could not read any [{profile['field']}] vector from [{profile['index']}]")
    return probes


def exact_script(profile):
    return SIMILARITY_SCRIPTS[profile["similarity"]].format(field=profile["field"])


def probe_digest(profile, vector, overfetch):
    payload = json.dumps(
        [profile["index"], profile["field"], profile["similarity"], overfetch, [round(value, 6) for value in vector]],
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


def exact_neighbours(client, profile, vector, overfetch, timeout="5m"):
    """Exhaustive top-``overfetch`` neighbours, with scores, via a full script_score scan."""
    body = {
        "size": overfetch,
        "_source": False,
        "track_total_hits": False,
        "timeout": timeout,
        "query": {
            "script_score": {
                "query": {"exists": {"field": profile["field"]}},
                "script": {"source": exact_script(profile), "params": {"qv": vector}},
            }
        },
    }
    result = client.request("POST", f"{index_path(profile['index'])}/_search", body)
    if result.get("timed_out"):
        raise TuneError("the exact ground-truth scan timed out; raise exact_timeout or lower probe_queries")
    return [{"id": hit["_id"], "score": hit["_score"]} for hit in result["hits"]["hits"]]


def ground_truth(client, profile, probes, k, overfetch=None, timeout="5m", cache_dir=CACHE_DIR, progress=None):
    """Exact neighbours per probe, memoized on disk because the full scan is the expensive part."""
    overfetch = max(k, min(overfetch or k * 3, 1000))
    cache_path = Path(cache_dir) / f"{hashlib.sha256(profile['index'].encode()).hexdigest()[:16]}-{profile['field']}.json"
    cached = {}
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text())
        except (OSError, ValueError):
            cached = {}
    truth, misses = [], 0
    for position, probe in enumerate(probes):
        key = probe_digest(profile, probe["vector"], overfetch)
        neighbours = cached.get(key)
        if neighbours is None:
            neighbours = exact_neighbours(client, profile, probe["vector"], overfetch, timeout)
            cached[key] = neighbours
            misses += 1
            if progress:
                progress(f"exact scan {position + 1}/{len(probes)}")
        top = neighbours[:k]
        if len(top) < k:
            raise TuneError(f"the index returned only {len(top)} exact neighbours; lower k below {k}")
        # Tie tolerance: anything scoring at least as well as the k-th exact neighbour is a
        # legitimate top-k answer, so an approximate hit on a tied document is not a miss.
        cutoff = top[-1]["score"]
        truth.append({"ids": {entry["id"] for entry in neighbours if entry["score"] >= cutoff}, "cutoff": cutoff})
    if misses:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cached))
    return truth, {"overfetch": overfetch, "computed": misses, "reused": len(probes) - misses}


def knn_body(profile, config, vector, k):
    knn = {"field": profile["field"], "query_vector": vector, "k": k, "num_candidates": config["num_candidates"]}
    if config.get("visit_percentage") is not None:
        knn["visit_percentage"] = config["visit_percentage"]
    elif config.get("budget_multiplier") is not None:
        knn["visit_policy"] = {"budget_multiplier": config["budget_multiplier"]}
    if config.get("oversample") is not None:
        knn["rescore_vector"] = {"oversample": config["oversample"]}
    return {"size": k, "_source": False, "track_total_hits": False, "knn": knn}


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))], 3)


def measure(client, profile, config, probes, truth, k, repeats=3, warmup=1):
    """Recall@k against exact ground truth plus server latency, for one configuration."""
    path = f"{index_path(profile['index'])}/_search"
    recalls, took, wall = [], [], []
    for probe, expected in zip(probes, truth):
        body = knn_body(profile, config, probe["vector"], k)
        for iteration in range(warmup + repeats):
            start = time.perf_counter()
            result = client.request("POST", path, body)
            elapsed = (time.perf_counter() - start) * 1000
            if result.get("timed_out"):
                raise TuneError("a tuning search timed out; the measurement would be meaningless")
            if iteration < warmup:
                continue
            took.append(float(result["took"]))
            wall.append(elapsed)
        returned = {hit["_id"] for hit in result["hits"]["hits"]}
        recalls.append(len(returned & expected["ids"]) / k)
    return {
        "config": dict(config),
        "recall_mean": round(statistics.fmean(recalls), 4),
        "recall_p10": round(percentile(recalls, 0.10), 4),
        "recall_min": round(min(recalls), 4),
        "took_mean_ms": round(statistics.fmean(took), 3),
        "took_p90_ms": percentile(took, 0.90),
        "client_p50_ms": percentile(wall, 0.50),
        "samples": len(took),
    }


def ladder(values, floor=None, ceiling=None):
    return tuple(value for value in values if (floor is None or value >= floor) and (ceiling is None or value <= ceiling))


def cheaper(candidate, incumbent):
    """Prefer lower server latency, then fewer candidates, so ties resolve to less work."""
    if incumbent is None:
        return True
    key = (candidate["took_mean_ms"], candidate["config"]["num_candidates"])
    return key < (incumbent["took_mean_ms"], incumbent["config"]["num_candidates"])


def tune(
    client,
    profile,
    probes,
    truth,
    k=10,
    target_recall=0.95,
    latency_budget_ms=None,
    max_num_candidates=3200,
    repeats=3,
    warmup=1,
    max_seconds=600,
    progress=None,
):
    """Staged coordinate search: candidates, then exploration budget, then oversample.

    Recall rises with each knob and latency rises with it, so each stage walks one
    ladder until the target is met and then tries to give budget back on the others.
    The full set of measured points is returned, not just the winner.
    """
    deadline = time.monotonic() + max_seconds
    measured, seen = [], {}

    def probe_config(config, stage):
        key = json.dumps(config, sort_keys=True)
        if key in seen:
            return seen[key]
        if time.monotonic() > deadline:
            return None
        result = measure(client, profile, config, probes, truth, k, repeats, warmup)
        result["stage"] = stage
        seen[key] = result
        measured.append(result)
        if progress:
            progress(
                f"{stage}: {config} -> recall {result['recall_mean']:.3f} took {result['took_mean_ms']:.2f}ms"
            )
        return result

    def acceptable(result):
        return (
            result is not None
            and result["recall_mean"] >= target_recall
            and (latency_budget_ms is None or result["took_mean_ms"] <= latency_budget_ms)
        )

    baseline_config = {"num_candidates": max(k, min(100, max_num_candidates))}
    baseline = probe_config(baseline_config, "baseline")

    candidates = ladder(NUM_CANDIDATE_LADDER, floor=k, ceiling=max_num_candidates) or (max(k, 10),)
    best = baseline if acceptable(baseline) else None
    for value in candidates:
        if best is not None:
            break
        trial = probe_config({"num_candidates": value}, "candidates")
        if acceptable(trial):
            best = trial
    chosen = dict(best["config"]) if best else {"num_candidates": candidates[-1]}

    if profile["ivf"]:
        # Target already met: hand exploration budget back. Not met: spend more of it.
        budgets = ladder(VISIT_LADDER, ceiling=1.0) if best else ladder(VISIT_LADDER, floor=1.5)
        for value in budgets:
            trial = probe_config({**chosen, "budget_multiplier": value}, "visit_budget")
            if acceptable(trial):
                chosen, best = dict(trial["config"]), trial
                break

    if profile["quantized"]:
        for value in OVERSAMPLE_LADDER:
            trial = probe_config({**chosen, "oversample": value}, "oversample")
            if acceptable(trial) and cheaper(trial, best):
                chosen, best = dict(trial["config"]), trial

    # With the other knobs tuned, the candidate count chosen earlier may now be generous.
    for value in reversed([value for value in candidates if value < chosen["num_candidates"]]):
        trial = probe_config({**chosen, "num_candidates": value}, "candidates_retry")
        if not acceptable(trial):
            break
        chosen, best = dict(trial["config"]), trial

    passing = [result for result in measured if acceptable(result)]
    winner = min(passing, key=lambda r: (r["took_mean_ms"], r["config"]["num_candidates"])) if passing else None
    fallback = max(measured, key=lambda r: (r["recall_mean"], -r["took_mean_ms"])) if measured else None
    return {
        "recommended": winner or fallback,
        "target_met": winner is not None,
        "baseline": baseline,
        "measured": measured,
        "pareto": pareto(measured),
        "stopped_early": time.monotonic() > deadline,
    }


def pareto(measured):
    """Configurations not beaten on both recall and latency by another measured point.

    Points with identical recall and latency do not dominate each other, so the first
    one measured is kept and the rest dropped: the frontier is for choosing a trade-off,
    and repeating one trade-off under several knob settings does not add a choice.
    """
    frontier = [
        result
        for result in measured
        if not any(
            other["recall_mean"] >= result["recall_mean"]
            and other["took_mean_ms"] <= result["took_mean_ms"]
            and other is not result
            and (other["recall_mean"], -other["took_mean_ms"]) > (result["recall_mean"], -result["took_mean_ms"])
            for other in measured
        )
    ]
    distinct, seen = [], set()
    for result in sorted(frontier, key=lambda result: result["took_mean_ms"]):
        key = (result["recall_mean"], result["took_mean_ms"])
        if key not in seen:
            seen.add(key)
            distinct.append(result)
    return distinct


def example_query(profile, config, k):
    body = knn_body(profile, config, ["<query vector>"], k)
    body["_source"] = False
    return body


def run(client, index, request, progress=None):
    """End-to-end tuning run. ``request`` is the validated endpoint body."""
    profile = profile_index(client, index, request.get("field"))
    k = int(request.get("k", 10))
    if k < 1:
        raise TuneError("[k] must be at least 1")
    count = int(request.get("probe_queries", 24))
    if not 1 <= count <= 500:
        raise TuneError("[probe_queries] must be between 1 and 500")
    target = float(request.get("target_recall", 0.95))
    if not 0 < target <= 1:
        raise TuneError("[target_recall] must be greater than 0 and at most 1")

    started = time.time()
    probes = collect_probes(
        client,
        profile,
        count,
        seed=int(request.get("seed", 42)),
        supplied=request.get("query_vectors"),
        use_cache=bool(request.get("use_query_cache", True)),
    )
    if progress:
        progress(f"{len(probes)} probe queries from {probes[0]['origin']}")
    truth, truth_stats = ground_truth(
        client,
        profile,
        probes,
        k,
        overfetch=request.get("exact_overfetch"),
        timeout=request.get("exact_timeout", "5m"),
        progress=progress,
    )
    outcome = tune(
        client,
        profile,
        probes,
        truth,
        k=k,
        target_recall=target,
        latency_budget_ms=request.get("latency_budget_ms"),
        max_num_candidates=int(request.get("max_num_candidates", 3200)),
        repeats=int(request.get("repeats", 3)),
        warmup=int(request.get("warmup", 1)),
        max_seconds=float(request.get("max_seconds", 600)),
        progress=progress,
    )

    recommended = outcome["recommended"]
    baseline = outcome["baseline"]
    speedup = None
    if recommended and baseline and recommended["took_mean_ms"] > 0:
        speedup = round(baseline["took_mean_ms"] / recommended["took_mean_ms"], 2)
    return {
        "index": profile["index"],
        "field": profile["field"],
        "k": k,
        "target_recall": target,
        "target_met": outcome["target_met"],
        "profile": profile,
        "recommended": recommended,
        "example_query": example_query(profile, recommended["config"], k) if recommended else None,
        "baseline": baseline,
        "speedup_vs_baseline": speedup,
        "pareto": outcome["pareto"],
        "measured": outcome["measured"],
        "ground_truth": {
            "mode": "exact_script_score",
            "probe_count": len(probes),
            "probe_origin": probes[0]["origin"],
            **truth_stats,
        },
        "configs_measured": len(outcome["measured"]),
        "stopped_early": outcome["stopped_early"],
        "elapsed_seconds": round(time.time() - started, 2),
        "caveats": [
            "Recall is measured against an exhaustive script_score scan of this index, not relevance labels.",
            "Latency is server-reported took on this single-node workstation; it is not a capacity estimate.",
            "Probe queries from harvested document vectors are easier than real user queries.",
        ],
    }
