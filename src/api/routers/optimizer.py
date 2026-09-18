"""kNN parameter optimizer.

Was a second FastAPI app on :8098; now an admin-only slice of this one. Every
route keeps its old shape, so a caller only moves from `/indices/...` to
`/optimizer/indices/...`.

Two guards, both kept from the standalone service. `RequireAdmin` is the same
mock RBAC the rest of the admin surface uses. `TUNER_TOKEN`, when set, is an
extra shared secret — this path holds cluster credentials and will issue
thousands of searches on request, which is worth more than a spoofable header.
"""

import urllib.error
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from deps import RequireAdmin
from optimizer import queries, service, store
from optimizer.engine import ConfigurationError, TuneError, profile_index
from optimizer.space import active_knobs, example_query

IndexName = Annotated[str, Path(description="A single concrete index name, not a wildcard or alias list")]


def authorize(x_tuner_token: Annotated[str | None, Header()] = None) -> None:
    expected = service.token()
    if expected and x_tuner_token != expected:
        raise HTTPException(401, "set X-Tuner-Token to the value of TUNER_TOKEN")


router = APIRouter(
    prefix="/optimizer",
    tags=["optimizer"],
    dependencies=[Depends(authorize)],
)


class OptimizeRequest(BaseModel):
    """Body of ``POST /optimizer/indices/{index}/optimize``.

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
    """Body of ``POST /optimizer/queries/generate``."""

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


@router.get("/health", summary="Optimizer liveness and whether a run is in progress")
def health(_role: RequireAdmin) -> dict:
    """Unauthenticated liveness is `/health` on the app; this one reports the
    optimizer's own state, which needs the cluster URL and is therefore admin."""
    return {
        "status": "ok",
        "service": service.SERVICE,
        "elasticsearch": service.cluster_args().url,
        "configured": service.configured(),
        "busy": service.LOCK.locked(),
        "fitted_models": sorted(f"{index}:{field}:k{k}" for index, field, k in service.MODELS),
    }


@router.get("/indices/{index}/profile", summary="What the optimizer sees before measuring anything")
def profile(index: IndexName, _role: RequireAdmin, field: str | None = Query(None)) -> dict:
    described = profile_index(service.client(), index, field)
    knobs = active_knobs(described, 10)
    return {**described, "tunable_knobs": [knob.as_dict() for knob in knobs]}


@router.post("/indices/{index}/optimize", summary="Find the best recall/latency parameters for this index")
def run_optimize(index: IndexName, _role: RequireAdmin, body: OptimizeRequest | None = None) -> dict:
    # A sync def, so FastAPI runs this on a worker thread. The run is minutes of
    # blocking HTTP to Elasticsearch and CPU-bound scikit-learn; on the event loop
    # it would stall every other request for the duration.
    body = body or OptimizeRequest()
    client = service.client()
    if not service.LOCK.acquire(blocking=False):
        raise HTTPException(409, "an optimization is already running; overlapping runs corrupt each other's latency")
    try:
        from optimizer.optimize import optimize

        service.log(f"optimizing [{index}] {body.model_dump(exclude_none=True, exclude_defaults=True)}")
        result, surrogate = optimize(client, index, body.model_dump(), progress=service.log)
        service.remember(result, surrogate)
        service.log(
            f"done: {'met' if result['objective_met'] else 'MISSED'} objective over "
            f"{result['configs_measured']} configs in {result['elapsed_seconds']}s"
        )
        return result
    finally:
        service.LOCK.release()


@router.post("/indices/{index}/predict", summary="Predict recall and latency for configurations, no searches")
def predict(
    index: IndexName,
    body: PredictRequest,
    _role: RequireAdmin,
    field: str | None = Query(None),
    k: int = Query(10, ge=1),
) -> dict:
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


@router.post("/queries/generate", summary="Generate realistic shopper queries with Claude on Bedrock")
def generate_probe_queries(_role: RequireAdmin, body: GenerateQueriesRequest | None = None) -> dict:
    body = body or GenerateQueriesRequest()
    if not body.refresh:
        cached = queries.load_cache()
        if cached:
            return {"reused": True, "count": len(cached["queries"]), **cached, "vectors": None}
    # Generation calls Bedrock and loads the embedding model, so it takes the same
    # lock as tuning: both are slow, and a run starting mid-generation would measure
    # against a half-written probe file.
    if not service.LOCK.acquire(blocking=False):
        raise HTTPException(409, "a run is already in progress")
    try:
        result = queries.generate(
            count=body.count,
            batch_size=body.batch_size,
            model=body.model or queries.BEDROCK_MODEL,
            region=body.region or queries.BEDROCK_REGION,
            progress=service.log,
        )
        service.log(f"generated {result['count']} probe queries -> {result['cache_path']}")
        return {"reused": False, **result}
    finally:
        service.LOCK.release()


@router.get("/queries", summary="The cached generated probe queries")
def cached_probe_queries(_role: RequireAdmin) -> dict:
    cached = queries.load_cache()
    if not cached:
        raise HTTPException(404, "no generated queries yet; POST /optimizer/queries/generate first")
    return {
        "count": len(cached["queries"]),
        "dims": int(cached["vectors"].shape[1]),
        "generator_model": cached["generator_model"],
        "embedding_model": queries.EMBEDDING_MODEL,
        "cache_path": cached["path"],
        "queries": cached["queries"],
    }


@router.get("/indices/{index}/model", summary="Cross-validated accuracy of the fitted surfaces")
def model(
    index: IndexName,
    _role: RequireAdmin,
    field: str | None = Query(None),
    k: int = Query(10, ge=1),
) -> dict:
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


@router.delete("/indices/{index}/measurements", summary="Discard stored measurements for this index")
def forget(index: IndexName, _role: RequireAdmin, field: str | None = Query(None)) -> dict:
    described = profile_index(service.client(), index, field)
    removed = store.forget(described)
    service.forget_models(described["index"])
    return {"index": described["index"], "field": described["field"], "removed": removed}


@router.get("/indices/{index}/example-query", summary="A paste-ready _search body for one configuration")
def example(
    index: IndexName,
    _role: RequireAdmin,
    field: str | None = Query(None),
    k: int = Query(10, ge=1),
    num_candidates: int = Query(100, ge=1),
    budget_multiplier: float | None = Query(None, gt=0),
    oversample: float | None = Query(None, ge=1),
) -> dict:
    described = profile_index(service.client(), index, field)
    config = {"num_candidates": num_candidates, "budget_multiplier": budget_multiplier, "oversample": oversample}
    return example_query(described, {name: value for name, value in config.items() if value is not None}, k)


def _model_for(index: str, field: str | None, k: int) -> dict:
    candidates = [
        key for key in service.MODELS if key[0] == index and key[2] == k and (field is None or key[1] == field)
    ]
    if not candidates:
        raise HTTPException(404, f"no model fitted for [{index}] k={k}; POST /optimizer/indices/{index}/optimize first")
    return service.MODELS[candidates[0]]


def install_error_handlers(app: FastAPI) -> None:
    """Translate the optimizer's own failures into responses.

    Handlers are app-scoped in Starlette — a router cannot carry them — so this
    is called from `main.py` alongside `include_router`. Each one turns an
    exception that only this path raises into the status it deserves: a bad
    request, an unreachable cluster, or a service that was never configured.
    """

    @app.exception_handler(ConfigurationError)
    async def not_configured(request: Request, error: ConfigurationError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"error": str(error)})

    @app.exception_handler(TuneError)
    async def tune_error(request: Request, error: TuneError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": str(error)})

    @app.exception_handler(queries.QueryError)
    async def query_error(request: Request, error: queries.QueryError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": str(error)})

    @app.exception_handler(urllib.error.HTTPError)
    async def es_http_error(request: Request, error: urllib.error.HTTPError) -> JSONResponse:
        detail = error.read().decode("utf-8", "replace")[:2000]
        return JSONResponse(
            status_code=502, content={"error": f"Elasticsearch returned {error.code}", "detail": detail}
        )

    @app.exception_handler(urllib.error.URLError)
    async def es_unreachable(request: Request, error: urllib.error.URLError) -> JSONResponse:
        url = service.cluster_args().url
        return JSONResponse(status_code=502, content={"error": f"cannot reach Elasticsearch at {url}: {error.reason}"})
