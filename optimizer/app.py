r"""FastAPI service: given an index, find the kNN parameters that maximize recall and
minimize latency.

    .\env\Scripts\python.exe .\final\app.py

No prompt and no flags: the local cluster's password (``elastic`` /
``llvik9x=dooc6e*bVg0h``) is the built-in default, TLS verification is off for the local
self-signed certificate, and the port is 8098 because ``results/tune_service.py`` is
usually on 8099. Override any of it with ``--password``, ``--verify-tls``, ``--port``, or
the matching ``ELASTICSEARCH_*`` environment variables.

Interactive docs at http://127.0.0.1:8098/docs.

This process holds Elasticsearch credentials and will issue thousands of searches on
request, so it keeps the same three protections as the existing sidecar: it binds
loopback only, it can require an ``X-Tuner-Token`` header (set ``TUNER_TOKEN``), and it
runs one optimization at a time. The last one is not politeness -- latency is half the
objective, and two overlapping runs would each measure the other's load.
"""

import argparse
import os
import sys
import threading
import urllib.error
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

import queries
import store
from engine import LOCAL_ELASTIC_PASSWORD, Client, TuneError, profile_index
from optimize import optimize
from space import active_knobs, example_query

SERVICE = "knn-recall-latency-optimizer"

IndexName = Annotated[str, Path(description="A single concrete index name, not a wildcard or alias list")]


def log(message):
    print(f"[{datetime.now():%H:%M:%S}] [{SERVICE}] {message}", flush=True)


class OptimizeRequest(BaseModel):
    """Body of ``POST /indices/{index}/optimize``.

    With no ``target_recall`` the answer is the recall/latency frontier and the knee is
    recommended. Set ``target_recall`` to turn it into "cheapest configuration that
    still reaches this recall", or ``latency_budget_ms`` for "most recall inside this
    latency". Setting both constrains from both sides.
    """

    # Every field is optional, so an empty body is a valid request. The examples exist
    # because the generated docs page would otherwise prefill placeholders -- a field
    # named "string", a one-element query vector -- that are all rejected on arrival.
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"k": 10, "probe_queries": 4, "design_points": 6, "rounds": 1, "max_measurements": 10},
                {"k": 10, "probe_queries": 8},
                {"k": 10, "probe_queries": 8, "target_recall": 0.95},
                {"k": 10, "probe_queries": 8, "latency_budget_ms": 8},
            ]
        },
    )

    field: str | None = Field(None, description="dense_vector field; required only if the index has several")
    k: int = Field(10, ge=1, le=1000, description="Neighbours the application asks for")
    target_recall: float | None = Field(None, gt=0, le=1, description="Optional recall@k floor")
    latency_budget_ms: float | None = Field(None, gt=0, description="Optional server-took ceiling")

    probe_queries: int = Field(8, ge=1, le=500, description="Probe queries; the first run on a large index is slow")
    query_vectors: list[list[float]] | None = Field(None, description="Your own probe vectors; highest fidelity")
    generate_queries: bool = Field(
        False,
        description="Generate realistic shopper queries with Claude on Bedrock and use them as "
        "probes, instead of the self-retrieval product-text vectors. Cached after the first run",
    )
    refresh_queries: bool = Field(False, description="Regenerate the cached queries rather than reusing them")
    generator_model: str | None = Field(None, description="Bedrock model or inference-profile id")
    generator_region: str | None = Field(None, description="Bedrock region")
    query_cache: str | None = Field(
        None, description="Path to your own .npz of probe vectors; overrides the built-in ESCI cache"
    )
    use_query_cache: bool = Field(True, description="Use the saved ESCI query embeddings when the dims match")
    seed: int = Field(42, description="Seeds probe harvesting and the Sobol design")

    max_num_candidates: int = Field(3200, ge=1, le=100000)
    tune_visit_policy: bool = Field(True, description="Tune visit_policy.budget_multiplier on DiskBBQ fields")
    tune_oversample: bool = Field(True, description="Tune rescore_vector.oversample on quantized fields")

    model: Literal["auto", "gp", "gbt"] = Field("auto", description="Regressor: Gaussian process, monotonic GBT, or auto")
    design_points: int = Field(12, ge=3, le=200, description="Space-filling configurations measured before fitting")
    rounds: int = Field(3, ge=0, le=20, description="Predict-then-verify rounds after the design stage")
    proposals_per_round: int = Field(3, ge=1, le=10, description="Configurations verified per round")
    max_measurements: int = Field(
        28, ge=3, le=400, description="Cap on configurations measured this run; rows reused from store are free"
    )
    reuse_measurements: bool = Field(True, description="Seed the model with stored rows from earlier identical runs")

    repeats: int = Field(3, ge=1, le=50, description="Timed iterations per probe per configuration")
    warmup: int = Field(1, ge=0, le=20, description="Discarded iterations per probe per configuration")
    exact_overfetch: int | None = Field(None, ge=1, le=1000, description="Depth of the exact scan; defaults to 3k")
    exact_timeout: str = Field("5m", description="Timeout for one exact ground-truth scan")
    max_seconds: float = Field(900, gt=0, le=86400, description="Wall-clock search budget for this run")


class GenerateQueriesRequest(BaseModel):
    """Body of ``POST /queries/generate``."""

    model_config = ConfigDict(extra="forbid")

    count: int = Field(24, ge=1, le=500, description="Products to write a shopper query for")
    batch_size: int = Field(10, ge=1, le=50, description="Products per Bedrock call")
    model: str | None = Field(None, description="Bedrock model or inference-profile id")
    region: str | None = Field(None, description="Bedrock region")
    refresh: bool = Field(True, description="Regenerate even if a cache already exists")


class PredictRequest(BaseModel):
    """Score configurations against the fitted model without touching Elasticsearch."""

    model_config = ConfigDict(extra="forbid")

    configs: list[dict[str, float]] = Field(..., min_length=1, max_length=2000)


def cli():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=os.environ.get("ELASTICSEARCH_URL", "https://localhost:9200"))
    parser.add_argument("--user", default=os.environ.get("ELASTICSEARCH_USER", "elastic"))
    parser.add_argument(
        "--password",
        default=os.environ.get("ELASTICSEARCH_PASSWORD", LOCAL_ELASTIC_PASSWORD),
        help="Defaults to the local development cluster's password; no prompt is ever shown",
    )
    parser.add_argument("--ca-cert", default=os.environ.get("ELASTICSEARCH_CA_CERT") or None)
    # The local node serves HTTPS with a self-signed certificate, so verification is off
    # by default and there is nothing to remember to pass. --verify-tls turns it back on
    # for a cluster with a real certificate.
    parser.add_argument("--insecure", action="store_true", default=True, help=argparse.SUPPRESS)
    parser.add_argument(
        "--verify-tls",
        dest="insecure",
        action="store_false",
        help="Enforce TLS verification; the local self-signed endpoint will fail without --ca-cert",
    )
    parser.add_argument("--timeout", type=float, default=float(os.environ.get("ELASTICSEARCH_TIMEOUT", 900)))
    parser.add_argument("--host", default="127.0.0.1", help="Loopback only; this process holds cluster credentials")
    # 8098, because results/tune_service.py is commonly run on 8099 on this machine.
    parser.add_argument("--port", type=int, default=int(os.environ.get("OPTIMIZER_PORT", 8098)))
    return parser


def default_args():
    return SimpleNamespace(
        url=os.environ.get("ELASTICSEARCH_URL", "https://localhost:9200"),
        user=os.environ.get("ELASTICSEARCH_USER", "elastic"),
        ca_cert=os.environ.get("ELASTICSEARCH_CA_CERT") or None,
        insecure=os.environ.get("ELASTICSEARCH_INSECURE", "1").lower() not in ("0", "false", "no"),
        timeout=float(os.environ.get("ELASTICSEARCH_TIMEOUT", 900)),
        host="127.0.0.1",
        port=8099,
    )


def create_app(args=None, client=None):
    args = args or default_args()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.args = args
        # Built here only if the caller did not supply one. ``main`` builds it before
        # the server starts, so a missing password prompts on a real terminal rather
        # than inside the first request; tests inject a stub instead.
        app.state.client = client or Client(args)
        app.state.token = os.environ.get("TUNER_TOKEN")
        app.state.lock = threading.Lock()
        app.state.models = {}
        if not app.state.token:
            log("TUNER_TOKEN is not set: any local process can drive this service")
        log(f"ready against {args.url}")
        yield

    app = FastAPI(
        title="kNN recall/latency optimizer",
        version="1.0",
        lifespan=lifespan,
        description=(
            "Point it at a vector index. It measures a space-filling sample of kNN "
            "parameters against exhaustive ground truth, fits regression surfaces for "
            "recall and latency, optimizes on them, then verifies the winners by "
            "measuring them. Recommendations are always measured, never predicted."
        ),
    )

    def authorize(x_tuner_token: Annotated[str | None, Header()] = None):
        expected = app.state.token
        if expected and x_tuner_token != expected:
            raise HTTPException(401, "set X-Tuner-Token to the value of TUNER_TOKEN")

    @app.exception_handler(TuneError)
    async def tune_error(request: Request, error: TuneError):
        return JSONResponse(status_code=400, content={"error": str(error)})

    @app.exception_handler(urllib.error.HTTPError)
    async def es_http_error(request: Request, error: urllib.error.HTTPError):
        detail = error.read().decode("utf-8", "replace")[:2000]
        return JSONResponse(status_code=502, content={"error": f"Elasticsearch returned {error.code}", "detail": detail})

    @app.exception_handler(urllib.error.URLError)
    async def es_unreachable(request: Request, error: urllib.error.URLError):
        return JSONResponse(status_code=502, content={"error": f"cannot reach Elasticsearch at {args.url}: {error.reason}"})

    @app.get("/health", summary="Liveness and whether a run is in progress")
    def health():
        return {
            "status": "ok",
            "service": SERVICE,
            "elasticsearch": args.url,
            "busy": app.state.lock.locked(),
            "fitted_models": sorted(f"{index}:{field}:k{k}" for index, field, k in app.state.models),
        }

    @app.get("/indices/{index}/profile", summary="What the optimizer sees before measuring anything")
    def profile(index: IndexName, field: str | None = Query(None), _=Depends(authorize)):
        described = profile_index(app.state.client, index, field)
        knobs = active_knobs(described, 10)
        return {**described, "tunable_knobs": [knob.as_dict() for knob in knobs]}

    @app.post("/indices/{index}/optimize", summary="Find the best recall/latency parameters for this index")
    def run_optimize(index: IndexName, body: OptimizeRequest | None = None, _=Depends(authorize)):
        body = body or OptimizeRequest()
        if not app.state.lock.acquire(blocking=False):
            raise HTTPException(409, "an optimization is already running; overlapping runs corrupt each other's latency")
        try:
            log(f"optimizing [{index}] {body.model_dump(exclude_none=True, exclude_defaults=True)}")
            result, surrogate = optimize(app.state.client, index, body.model_dump(), progress=log)
            app.state.models[(result["index"], result["field"], result["k"])] = {
                "surrogate": surrogate,
                "field": result["field"],
                "fitted_at": datetime.now(timezone.utc).isoformat(),
                "objective": result["objective"],
            }
            log(
                f"done: {'met' if result['objective_met'] else 'MISSED'} objective over "
                f"{result['configs_measured']} configs in {result['elapsed_seconds']}s"
            )
            return result
        finally:
            app.state.lock.release()

    @app.post("/indices/{index}/predict", summary="Predict recall and latency for configurations, no searches")
    def predict(
        index: IndexName,
        body: PredictRequest,
        field: str | None = Query(None),
        k: int = Query(10, ge=1),
        _=Depends(authorize),
    ):
        entry = _model_for(index, field, k)
        surrogate = entry["surrogate"]
        names = [knob.name for knob in surrogate.knobs]
        predictions = []
        for config in body.configs:
            missing = [name for name in names if name not in config]
            if missing:
                raise HTTPException(400, f"configuration is missing {missing}; this model's knobs are {names}")
            clean, clamped = {}, []
            for knob in surrogate.knobs:
                requested = float(config[knob.name])
                if not knob.low <= requested <= knob.high:
                    clamped.append(knob.name)
                clean[knob.name] = knob.decode(knob.encode(min(max(requested, knob.low), knob.high)))
            prediction = {"config": clean, **surrogate.predict_one(clean)}
            if clamped:
                # Outside the box the surface was fitted in, a prediction is extrapolation
                # and the least reliable thing this service produces. Say so per row.
                prediction["clamped_to_model_range"] = clamped
            predictions.append(prediction)
        return {
            "index": index,
            "field": entry["field"],
            "k": k,
            "fitted_at": entry["fitted_at"],
            "model": surrogate.diagnostics,
            "verdict": surrogate.trust(),
            "predictions": predictions,
            "caveat": (
                "Predictions are interpolation between measured points, not measurements."
                " Verify a configuration you intend to ship by measuring it."
            ),
        }

    @app.post("/queries/generate", summary="Generate realistic shopper queries with Claude on Bedrock")
    def generate_probe_queries(body: GenerateQueriesRequest | None = None, _=Depends(authorize)):
        body = body or GenerateQueriesRequest()
        if not body.refresh:
            cached = queries.load_cache()
            if cached:
                return {"reused": True, "count": len(cached["queries"]), **cached, "vectors": None}
        # Generation calls Bedrock and loads the embedding model, so it takes the same
        # lock as tuning: both are slow, and a run starting mid-generation would measure
        # against a half-written probe file.
        if not app.state.lock.acquire(blocking=False):
            raise HTTPException(409, "a run is already in progress")
        try:
            result = queries.generate(
                count=body.count,
                batch_size=body.batch_size,
                model=body.model or queries.BEDROCK_MODEL,
                region=body.region or queries.BEDROCK_REGION,
                progress=log,
            )
            log(f"generated {result['count']} probe queries -> {result['cache_path']}")
            return {"reused": False, **result}
        finally:
            app.state.lock.release()

    @app.get("/queries", summary="The cached generated probe queries")
    def cached_probe_queries(_=Depends(authorize)):
        cached = queries.load_cache()
        if not cached:
            raise HTTPException(404, "no generated queries yet; POST /queries/generate first")
        return {
            "count": len(cached["queries"]),
            "dims": int(cached["vectors"].shape[1]),
            "generator_model": cached["generator_model"],
            "embedding_model": queries.EMBEDDING_MODEL,
            "cache_path": cached["path"],
            "queries": cached["queries"],
        }

    @app.get("/indices/{index}/model", summary="Cross-validated accuracy of the fitted surfaces")
    def model(index: IndexName, field: str | None = Query(None), k: int = Query(10, ge=1), _=Depends(authorize)):
        entry = _model_for(index, field, k)
        surrogate = entry["surrogate"]
        return {
            "index": index,
            "k": k,
            "fitted_at": entry["fitted_at"],
            "objective": entry["objective"],
            "diagnostics": surrogate.diagnostics,
            "verdict": surrogate.trust(),
            "knobs": [knob.as_dict() for knob in surrogate.knobs],
            "training_rows": surrogate.rows,
        }

    @app.delete("/indices/{index}/measurements", summary="Discard stored measurements for this index")
    def forget(index: IndexName, field: str | None = Query(None), _=Depends(authorize)):
        described = profile_index(app.state.client, index, field)
        removed = store.forget(described)
        app.state.models = {key: value for key, value in app.state.models.items() if key[0] != described["index"]}
        return {"index": described["index"], "field": described["field"], "removed": removed}

    @app.get("/indices/{index}/example-query", summary="A paste-ready _search body for one configuration")
    def example(
        index: IndexName,
        field: str | None = Query(None),
        k: int = Query(10, ge=1),
        num_candidates: int = Query(100, ge=1),
        budget_multiplier: float | None = Query(None, gt=0),
        oversample: float | None = Query(None, ge=1),
        _=Depends(authorize),
    ):
        described = profile_index(app.state.client, index, field)
        config = {"num_candidates": num_candidates, "budget_multiplier": budget_multiplier, "oversample": oversample}
        return example_query(described, {name: value for name, value in config.items() if value is not None}, k)

    def _model_for(index, field, k):
        candidates = [key for key in app.state.models if key[0] == index and key[2] == k and (field is None or key[1] == field)]
        if not candidates:
            raise HTTPException(
                404,
                f"no model fitted for [{index}] k={k}; POST /indices/{index}/optimize first",
            )
        return app.state.models[candidates[0]]

    return app


app = create_app()


def main():
    args = cli().parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("Refusing to bind a credentialed optimizer to a non-loopback address")
    import uvicorn

    # Client reads the password from the environment; this makes --password authoritative
    # and guarantees the prompt in kibana_benchmark.Client is never reached.
    os.environ["ELASTICSEARCH_PASSWORD"] = args.password
    client = Client(args)
    uvicorn.run(create_app(args, client=client), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
