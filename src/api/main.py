"""Fovea API.

Search, ingest, and measurement over an Elasticsearch index of 1.2M Amazon ESCI
products. `/search` is real hybrid retrieval — the query is embedded with the
index's own encoder, BM25 and kNN are fused by RRF in the cluster — and every
query it answers is recorded in a SQLite log that the `/benchmarks` routes
aggregate into latency, recall and cost.

Ingest (`/documents`) is still the scaffold's simulation; its seams are marked
`# TODO(logic):` in services/ingest.py.

Run: uvicorn main:app --reload
"""

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def _load_env(path: Path) -> None:
    """Fallback `.env` reader for when python-dotenv is not installed.

    Search and benchmarks need the cluster credentials, so loading them cannot be
    contingent on an optional dependency. Existing variables win, so an
    explicitly exported value is never overwritten by the file.
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


# Before any router imports, so a module reading an ELASTICSEARCH_* variable at
# import time sees it.
try:
    from dotenv import load_dotenv

    load_dotenv(ENV_FILE)
except ImportError:
    _load_env(ENV_FILE)

import db  # noqa: E402
from models import Health  # noqa: E402
from routers import benchmarks, documents, optimizer, parameters, search, settings  # noqa: E402

VERSION = "0.1.0"

app = FastAPI(
    title="Fovea API",
    version=VERSION,
    description="Search for e-commerce sellers, demoed on Amazon's ESCI dataset.",
)

# The browser calls this API directly, so every origin the web app is served
# from has to be listed. Comma-separated in CORS_ALLOW_ORIGINS to add a deployed
# origin without editing this file; the local dev origins are always allowed.
CORS_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]
CORS_ORIGINS += [
    origin.strip()
    for origin in os.environ.get("CORS_ALLOW_ORIGINS", "").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def open_query_log() -> None:
    """Create the SQLite schema before the first request rather than inside it,
    so a permissions or disk problem shows up at boot."""
    db.connect()


@app.get("/health", response_model=Health, tags=["health"])
def health() -> Health:
    return Health(version=VERSION)


app.include_router(search.router)
app.include_router(documents.router)
app.include_router(parameters.router)
app.include_router(settings.router)
app.include_router(benchmarks.router)

# Real, not dummy: the only routes here that talk to a live Elasticsearch. They
# need TUNER_TOKEN and the ELASTICSEARCH_* variables, and answer 503 without
# them, so the rest of the API still runs on a machine with no cluster.
app.include_router(optimizer.router)
optimizer.install_error_handlers(app)
