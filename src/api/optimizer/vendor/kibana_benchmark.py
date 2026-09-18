"""Run or upload BBQ benchmarks and generate a Kibana 9.2 dashboard."""

import argparse
import base64
import csv
import getpass
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
METRICS_INDEX = "bbq-benchmark-events"
DASHBOARD_ID = "bbq-live-benchmark"


def now():
    return datetime.now(timezone.utc).isoformat()


class Client:
    def __init__(self, args):
        parsed = urllib.parse.urlparse(args.url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.query:
            raise ValueError("Use an http(s) Elasticsearch URL without credentials or query parameters")
        self.url = args.url.rstrip("/")
        self.timeout = args.timeout
        self.context = ssl.create_default_context(cafile=args.ca_cert)
        if args.insecure:
            self.context = ssl._create_unverified_context()
        api_key = os.environ.get("ELASTICSEARCH_API_KEY")
        if api_key:
            self.authorization = f"ApiKey {api_key}"
        else:
            password = os.environ.get("ELASTICSEARCH_PASSWORD") or getpass.getpass("Elasticsearch password: ")
            token = base64.b64encode(f"{args.user}:{password}".encode()).decode()
            self.authorization = f"Basic {token}"

    def request(self, method, path, payload=None):
        raw = payload if isinstance(payload, str) else json.dumps(payload, allow_nan=False) if payload is not None else None
        request = urllib.request.Request(
            self.url + path,
            data=raw.encode() if raw is not None else None,
            method=method,
            headers={
                "Authorization": self.authorization,
                "Content-Type": "application/x-ndjson" if isinstance(payload, str) else "application/json",
            },
        )
        with urllib.request.urlopen(request, context=self.context, timeout=self.timeout) as response:
            return json.load(response)


def index_path(index):
    if not index or any(character in index for character in "/*?,# "):
        raise ValueError("Use a single concrete index name, not a wildcard or index list")
    return "/" + urllib.parse.quote(index, safe="")


def ensure_metrics(client, index):
    properties = {
        "@timestamp": {"type": "date"},
        **{field: {"type": "keyword"} for field in (
            "run_id", "label", "target_index", "origin", "mode", "error", "model",
            "visit_policy", "elasticsearch_version", "expected_document_id",
        )},
        **{field: {"type": "integer"} for field in (
            "iteration", "query_example_index", "k", "num_candidates", "hit_count", "failure",
        )},
        **{field: {"type": "double"} for field in (
            "latency_ms", "elasticsearch_took_ms", "self_hit_at_k", "reciprocal_rank", "visit_percentage",
        )},
        "success": {"type": "boolean"},
    }
    try:
        client.request("PUT", index_path(index), {
            "settings": {"number_of_shards": 1, "number_of_replicas": 0, "refresh_interval": "5s"},
            "mappings": {"dynamic": "strict", "properties": properties},
        })
    except urllib.error.HTTPError as error:
        body = json.loads(error.read())
        if error.code != 400 or body.get("error", {}).get("type") != "resource_already_exists_exception":
            raise RuntimeError(f"Cannot create metrics index (HTTP {error.code})") from None


def publish(client, index, events):
    lines = []
    for event in events:
        lines.extend((
            json.dumps({"index": {"_id": f"{event['run_id']}:{event['iteration']}"}}),
            json.dumps(event, allow_nan=False),
        ))
    result = client.request("POST", index_path(index) + "/_bulk", "\n".join(lines) + "\n")
    if result.get("errors"):
        failures = [item["index"].get("status") for item in result["items"] if item["index"].get("error")]
        raise RuntimeError(f"Metrics upload failed; bulk statuses: {failures[:5]}. Local events are retained.")


def search_payload(vector, text, args):
    knn = {"field": "embedding", "query_vector": vector, "k": args.k, "num_candidates": args.num_candidates}
    if args.visit_percentage is not None:
        knn["visit_percentage"] = args.visit_percentage
    payload = {"size": args.k, "_source": ["product_id"]}
    if args.mode != "bm25":
        payload["knn"] = knn
    if args.mode != "dense":
        payload["query"] = {"match": {"text": text}}
    return payload


def measurement(result, elapsed, expected_id):
    hits = result.get("hits", {}).get("hits", [])
    complete = not result.get("timed_out", False) and result.get("_shards", {}).get("failed", 0) == 0
    hit_ids = [str(hit["_id"]) for hit in hits]
    rank = hit_ids.index(expected_id) + 1 if expected_id in hit_ids else None
    return {
        "latency_ms": elapsed,
        "elasticsearch_took_ms": result.get("took"),
        "hit_count": len(hits),
        "success": complete,
        "failure": int(not complete),
        "self_hit_at_k": int(rank is not None) if complete else None,
        "reciprocal_rank": (1 / rank if rank else 0) if complete else None,
        "error": "" if complete else "partial_or_timed_out",
    }


def load_queries(args):
    import numpy as np

    with args.examples.open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))[:args.query_count]
    if len(rows) != args.query_count or any(not row.get("document_id") or not row.get("query_text") for row in rows):
        raise ValueError("Examples must contain enough nonempty document_id and query_text values")
    with np.load(args.query_cache, allow_pickle=True) as cache:
        if cache["query_texts"].tolist()[:len(rows)] != [row["query_text"] for row in rows]:
            raise ValueError("Query cache does not match the examples; no embeddings were changed")
        vectors = cache["vectors"][:len(rows)].astype(float)
        model = str(cache["model_name"].item())
    if vectors.ndim != 2 or len(vectors) != len(rows) or not np.isfinite(vectors).all():
        raise ValueError("Query cache contains invalid vectors")
    return rows, vectors, model


def preflight(client, args, rows, dimensions):
    path = index_path(args.index)
    mappings = client.request("GET", path + "/_mapping")
    if len(mappings) != 1:
        raise ValueError("Target must resolve to exactly one index")
    fields = next(iter(mappings.values()))["mappings"]["properties"]
    vector = fields.get("embedding", {})
    if vector.get("index_options", {}).get("type") != "bbq_disk" or vector.get("dims") != dimensions:
        raise ValueError("Target must have embedding: bbq_disk with dimensions matching the query cache")
    if args.mode != "dense" and fields.get("text", {}).get("type") != "text":
        raise ValueError("Hybrid/BM25 mode requires a mapped text field named text")
    docs = client.request("POST", path + "/_mget", {
        "docs": [{"_id": row["document_id"], "_source": False} for row in rows],
    }).get("docs", [])
    if len(docs) != len(rows) or any(not doc.get("found") or doc.get("error") for doc in docs):
        raise ValueError("The hosted index is missing sampled document IDs; use the same corpus and IDs")


def run(args):
    if args.index == args.metrics_index:
        raise ValueError("Search and metrics indices must be different")
    rows, vectors, model = load_queries(args)
    client = Client(args)
    version = client.request("GET", "/")["version"]["number"]
    preflight(client, args, rows, vectors.shape[1])
    ensure_metrics(client, args.metrics_index)
    run_id = str(uuid.uuid4())
    output = args.output or ROOT / "benchmarks" / "hosted-BBQ" / f"{run_id}.jsonl"
    output.parent.mkdir(parents=True, exist_ok=True)
    path = index_path(args.index) + "/_search"
    common = {
        "run_id": run_id, "label": args.label, "target_index": args.index,
        "origin": "live", "mode": args.mode, "model": model,
        "k": args.k, "num_candidates": args.num_candidates,
        "visit_percentage": args.visit_percentage,
        "visit_policy": "index_default" if args.visit_percentage is None else "automatic" if args.visit_percentage == 0 else "explicit",
        "elasticsearch_version": version,
    }
    print(f"Run {run_id}; Elasticsearch {version}; local events: {output}", flush=True)
    with output.open("x", encoding="utf-8") as destination:
        for iteration in range(args.warmup):
            query_index = iteration % len(rows)
            result = client.request("POST", path, search_payload(vectors[query_index].tolist(), rows[query_index]["query_text"], args))
            if not measurement(result, 0, rows[query_index]["document_id"])["success"]:
                raise RuntimeError("Warmup returned partial results")
        print(f"Warmup complete: {args.warmup}; measuring {args.iterations} searches", flush=True)
        pending = []
        for iteration in range(args.iterations):
            query_index = iteration % len(rows)
            row = rows[query_index]
            payload = search_payload(vectors[query_index].tolist(), row["query_text"], args)
            timestamp = now()
            started = time.perf_counter()
            try:
                result = client.request("POST", path, payload)
                measured = measurement(result, (time.perf_counter() - started) * 1000, row["document_id"])
            except (OSError, ValueError) as error:
                measured = {
                    "latency_ms": (time.perf_counter() - started) * 1000,
                    "success": False, "failure": 1,
                    "error": f"HTTP_{error.code}" if isinstance(error, urllib.error.HTTPError) else type(error).__name__,
                }
            event = {
                **common, **measured, "@timestamp": timestamp, "iteration": iteration + 1,
                "query_example_index": query_index, "expected_document_id": row["document_id"],
            }
            destination.write(json.dumps(event, allow_nan=False) + "\n")
            destination.flush()
            pending.append(event)
            if len(pending) >= args.batch_size or iteration + 1 == args.iterations:
                publish(client, args.metrics_index, pending)
                print(f"Published {iteration + 1}/{args.iterations}; last search {measured['latency_ms']:.2f} ms", flush=True)
                pending.clear()
    print("Complete. Dashboard visibility follows the index refresh interval (5 seconds).", flush=True)


def upload(args):
    client = Client(args)
    ensure_metrics(client, args.metrics_index)
    for path in args.files:
        if path.suffix == ".jsonl":
            with path.open(encoding="utf-8") as source:
                events = [json.loads(line) for line in source if line.strip()]
        else:
            with path.open(encoding="utf-8") as source:
                report = json.load(source)
            summary = report["summary"]
            run_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{args.label}:{path.name}:{summary['started_at']}"))
            events = [{
                "@timestamp": summary["started_at"], "run_id": run_id,
                "label": args.label, "target_index": summary["index"],
                "origin": "historical", "mode": "hybrid", "model": summary["model"],
                "k": summary["k"], "num_candidates": summary["num_candidates"],
                "visit_policy": "index_default", "iteration": row["iteration"],
                "query_example_index": row["query_example_index"],
                "expected_document_id": row["expected_document_id"],
                "latency_ms": row["latency_ms"], "elasticsearch_took_ms": row["elasticsearch_took_ms"],
                "hit_count": row["hit_count"], "self_hit_at_k": row["recall_at_k"],
                "reciprocal_rank": row["reciprocal_rank"],
            } for row in report["rows"]]
        for offset in range(0, len(events), args.batch_size):
            publish(client, args.metrics_index, events[offset:offset + args.batch_size])
        print(f"Uploaded {len(events)} events from {path.name}", flush=True)


def dashboard_objects(index):
    def spec(aggregations, property_path, transforms, mark, encoding):
        return {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "data": {"url": {
                "%context%": True, "%timefield%": "@timestamp", "index": index,
                "body": {"size": 0, "aggs": aggregations},
            }, "format": {"property": property_path}},
            "transform": transforms, "mark": mark, "encoding": encoding,
        }

    run_group = {
        "terms": {"field": "run_id", "size": 50, "order": {"latest": "desc"}},
        "aggs": {
            "latest": {"max": {"field": "@timestamp"}},
            "label": {"terms": {"field": "label", "size": 1}},
            "samples": {"filter": {"bool": {"must_not": [{"term": {"success": False}}]}}, "aggs": {
                "mean": {"avg": {"field": "latency_ms"}},
                "percentiles": {"percentiles": {"field": "latency_ms", "percents": [50, 95, 99]}},
                "server": {"avg": {"field": "elasticsearch_took_ms"}},
                "hit": {"avg": {"field": "self_hit_at_k"}},
                "mrr": {"avg": {"field": "reciprocal_rank"}},
            }},
            "failures": {"sum": {"field": "failure"}},
            "live_count": {"value_count": {"field": "success"}},
        },
    }
    label_transform = [{"calculate": "datum.label.buckets[0].key + ' / ' + substring(datum.key, 0, 8)", "as": "run"}]
    latency = spec({"runs": run_group}, "aggregations.runs.buckets", label_transform + [
        {"calculate": "datum.samples.mean.value", "as": "Mean"},
        {"calculate": "datum.samples.percentiles.values['50.0']", "as": "p50"},
        {"calculate": "datum.samples.percentiles.values['95.0']", "as": "p95"},
        {"calculate": "datum.samples.percentiles.values['99.0']", "as": "p99"},
        {"calculate": "datum.samples.server.value", "as": "Server mean"},
        {"fold": ["Mean", "p50", "p95", "p99", "Server mean"], "as": ["metric", "ms"]},
    ], "bar", {
        "x": {"field": "run", "type": "nominal", "title": "Run"},
        "xOffset": {"field": "metric"},
        "y": {"field": "ms", "type": "quantitative", "title": "Latency (ms)"},
        "color": {"field": "metric", "type": "nominal"},
        "tooltip": [{"field": "run"}, {"field": "metric"}, {"field": "ms", "format": ".2f"}, {"field": "samples.doc_count", "title": "Samples"}],
    })
    quality = spec({"runs": run_group}, "aggregations.runs.buckets", label_transform + [
        {"calculate": "datum.samples.hit.value", "as": "Self hit@k"},
        {"calculate": "datum.samples.mrr.value", "as": "MRR"},
        {"fold": ["Self hit@k", "MRR"], "as": ["metric", "value"]},
    ], "bar", {
        "x": {"field": "run", "type": "nominal"}, "xOffset": {"field": "metric"},
        "y": {"field": "value", "type": "quantitative", "scale": {"domain": [0, 1]}, "title": "Self-retrieval score"},
        "color": {"field": "metric", "type": "nominal"},
        "tooltip": [{"field": "run"}, {"field": "metric"}, {"field": "value", "format": ".4f"}],
    })
    failures = spec({"runs": run_group}, "aggregations.runs.buckets", label_transform + [
        {"filter": "datum.live_count.value > 0"},
        {"calculate": "datum.failures.value / datum.live_count.value", "as": "rate"},
    ], "bar", {
        "x": {"field": "run", "type": "nominal"},
        "y": {"field": "rate", "type": "quantitative", "axis": {"format": ".0%"}, "title": "Failed / attempted live searches"},
        "tooltip": [{"field": "run"}, {"field": "rate", "format": ".2%"}, {"field": "live_count.value", "title": "Attempts"}],
    })
    timeline = spec({"series": {
        "terms": {"field": "label", "size": 20}, "aggs": {"time": {
            "date_histogram": {"field": "@timestamp", "fixed_interval": "10s", "min_doc_count": 1},
            "aggs": {"samples": {"filter": {"term": {"success": True}}, "aggs": {
                "mean": {"avg": {"field": "latency_ms"}},
            }}},
        }},
    }}, "aggregations.series.buckets", [
        {"flatten": ["time.buckets"], "as": ["bucket"]},
        {"filter": "datum.bucket.samples.doc_count > 0"},
    ], {"type": "line", "point": True}, {
        "x": {"field": "bucket.key", "type": "temporal", "title": "Time (10-second buckets)"},
        "y": {"field": "bucket.samples.mean.value", "type": "quantitative", "title": "Mean client latency (ms)"},
        "color": {"field": "key", "type": "nominal", "title": "Label"},
        "tooltip": [{"field": "key"}, {"field": "bucket.key", "type": "temporal"}, {"field": "bucket.samples.mean.value", "format": ".2f"}],
    })
    charts = [
        ("latency", "Latency by run (successful searches; latest 50 runs)", latency),
        ("timeline", "Live client latency by label", timeline),
        ("quality", "Source-product self-retrieval (not ANN recall)", quality),
        ("failures", "Live search failure rate", failures),
    ]
    objects = [{"type": "index-pattern", "id": "bbq-benchmark-events-view", "attributes": {
        "title": index, "name": "BBQ benchmark events", "timeFieldName": "@timestamp",
    }, "references": []}]
    panels = []
    references = [{"name": "kibanaSavedObjectMeta.searchSourceJSON.index", "type": "index-pattern", "id": "bbq-benchmark-events-view"}]
    for position, (name, title, chart) in enumerate(charts):
        object_id = f"{DASHBOARD_ID}-{name}"
        reference_name = f"panel_{position}"
        objects.append({"type": "visualization", "id": object_id, "attributes": {
            "title": title, "description": "BBQ benchmark measurements",
            "visState": json.dumps({"title": title, "type": "vega", "aggs": [], "params": {"spec": json.dumps(chart)}}),
            "uiStateJSON": "{}", "version": 1,
            "kibanaSavedObjectMeta": {"searchSourceJSON": "{}"},
        }, "references": []})
        panels.append({
            "version": "9.2.0", "type": "visualization", "panelIndex": str(position),
            "panelRefName": reference_name, "embeddableConfig": {},
            "gridData": {"x": (position % 2) * 24, "y": (position // 2) * 16, "w": 24, "h": 16, "i": str(position)},
        })
        references.append({"name": reference_name, "type": "visualization", "id": object_id})
    objects.append({"type": "dashboard", "id": DASHBOARD_ID, "attributes": {
        "title": "BBQ | Live benchmark", "description": "Warm, serial search workload. Historical quality is self-retrieval, not exact-neighbor recall. Filter label, run_id, origin, mode, and target_index.",
        "panelsJSON": json.dumps(panels), "optionsJSON": json.dumps({"useMargins": True, "hidePanelTitles": False}),
        "version": 1, "timeRestore": True, "timeFrom": "now-24h", "timeTo": "now",
        "refreshInterval": {"pause": False, "value": 10000},
        "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps({"indexRefName": "kibanaSavedObjectMeta.searchSourceJSON.index", "query": {"query": "", "language": "kuery"}, "filter": []})},
    }, "references": references})
    return objects


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    dashboard = commands.add_parser("dashboard", help="Generate the importable Kibana saved objects")
    dashboard.add_argument("--metrics-index", default=METRICS_INDEX)
    dashboard.add_argument("--output", type=Path, default=ROOT / "benchmarks" / "kibana" / "bbq-dashboard.ndjson")
    live = commands.add_parser("run", help="Benchmark a hosted DiskBBQ index and publish live metrics")
    historical = commands.add_parser("upload", help="Upload existing benchmark JSON reports or replay live JSONL")
    for command in (live, historical):
        command.add_argument("--url", default=os.environ.get("ELASTICSEARCH_URL"), required=not os.environ.get("ELASTICSEARCH_URL"))
        command.add_argument("--user", default=os.environ.get("ELASTICSEARCH_USER", "elastic"))
        command.add_argument("--ca-cert")
        command.add_argument("--insecure", action="store_true", help="Disable certificate verification (development only)")
        command.add_argument("--timeout", type=float, default=60)
        command.add_argument("--metrics-index", default=METRICS_INDEX)
        command.add_argument("--label", required=True, help="Comparison label, for example ec2-bbq or local-bare")
        command.add_argument("--batch-size", type=int, default=20)
    live.add_argument("--index", default="esci-products-diskbbq")
    live.add_argument("--examples", type=Path, default=ROOT / "benchmarks" / "bare-BBQ" / "benchmark_examples.csv")
    live.add_argument("--query-cache", type=Path, default=Path(__file__).with_name("indexed_query_embeddings.npz"))
    live.add_argument("--query-count", type=int, default=100)
    live.add_argument("--iterations", type=int, default=1000)
    live.add_argument("--warmup", type=int, default=50)
    live.add_argument("--k", type=int, default=10)
    live.add_argument("--num-candidates", type=int, default=100)
    live.add_argument("--visit-percentage", type=float)
    live.add_argument("--mode", choices=["hybrid", "dense", "bm25"], default="hybrid")
    live.add_argument("--output", type=Path)
    historical.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        index_path(args.metrics_index)
        if args.command == "dashboard":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text("".join(json.dumps(item) + "\n" for item in dashboard_objects(args.metrics_index)), encoding="utf-8")
            print(args.output)
        else:
            if args.batch_size < 1 or args.timeout <= 0:
                raise ValueError("batch-size and timeout must be positive")
            if args.command == "run":
                if min(args.query_count, args.iterations, args.k) < 1 or args.warmup < 0 or not args.k <= args.num_candidates <= 10000:
                    raise ValueError("Require positive query-count/iterations/k, warmup >= 0, and k <= num-candidates <= 10000")
                if args.visit_percentage is not None and not 0 <= args.visit_percentage <= 100:
                    raise ValueError("visit-percentage must be between 0 and 100")
                run(args)
            else:
                upload(args)
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        parser.exit(1, f"Benchmark stopped: {error}\n")


if __name__ == "__main__":
    main()