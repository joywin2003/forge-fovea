"""Fovea API.

A thin interface layer: every route below is the real one, with the real
response shape, returning dummy data. Retrieval internals are a black box that
reports outcomes — the seams are marked `# TODO(logic):` and live in services/.

Run: uvicorn main:app --reload
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from models import Health
from routers import benchmarks, documents, parameters, search, settings

VERSION = "0.1.0"

app = FastAPI(
    title="Fovea API",
    version=VERSION,
    description="Search for e-commerce sellers, demoed on Amazon's ESCI dataset.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=Health, tags=["health"])
def health() -> Health:
    return Health(version=VERSION)


app.include_router(search.router)
app.include_router(documents.router)
app.include_router(parameters.router)
app.include_router(settings.router)
app.include_router(benchmarks.router)
