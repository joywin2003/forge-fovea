# Running Fovea

Fovea runs as two processes: a FastAPI backend on `:8000` and a Next.js frontend
on `:3000`. Search runs against a live Elasticsearch cluster holding the Amazon
ESCI catalog.

## Prerequisites

- Python 3.12 or newer
- Node 18 or newer, with npm
- Network access to the Elasticsearch cluster

## Project layout

```
src/api/     FastAPI backend    :8000
src/web/     Next.js frontend   :3000
.env         configuration, read from the repo root
```

## 1. Configuration

`.env` lives at the repository root. Copy the template and fill in the cluster
details:

```bash
cp .env.example .env
```

```ini
# Elasticsearch holding the ESCI product index
ELASTICSEARCH_URL=http://<cluster-host>:9200
ELASTICSEARCH_USER=elastic
ELASTICSEARCH_PASSWORD=<cluster-password>

# The index to search
ELASTIC_INDEX=esci-products

# Shared secret for the optimizer routes
TUNER_TOKEN=local-dev-token
```

`ELASTICSEARCH_PASSWORD` must hold a value — the backend uses its presence to
confirm the cluster is configured before it opens a connection.

## 2. Backend

```bash
cd src/api

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Dense and hybrid retrieval: the query encoder runs locally on CPU
.venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv/bin/pip install sentence-transformers peft

.venv/bin/uvicorn main:app --reload --port 8000
```

Start uvicorn from inside `src/api` — the application uses flat module imports
and resolves `.env` relative to that directory.

Interactive API documentation is at <http://localhost:8000/docs>.

## 3. Frontend

In a second terminal:

```bash
cd src/web
npm install
npm run dev
```

Open <http://localhost:3000>. The frontend targets `http://localhost:8000` by
default, so it needs no configuration. To point it elsewhere, set
`NEXT_PUBLIC_API_URL`.

## 4. Verify

```bash
# Backend is up
curl -s localhost:8000/health

# Cluster is reachable and configured
curl -s localhost:8000/optimizer/health \
  -H 'X-Role: admin' -H 'X-Tuner-Token: local-dev-token'

# Document count, read live from the index
curl -s localhost:8000/documents -H 'X-Role: admin'

# Search
curl -s -X POST localhost:8000/search \
  -H 'Content-Type: application/json' -H 'X-Role: customer' \
  -d '{"query":"running shoes for joggers","mode":"hybrid"}'
```

## Screens

| Screen | Path | Role |
| --- | --- | --- |
| Search | `/search` | customer, admin |
| Admin | `/admin` | admin |
| Benchmarks | `/benchmarks` | admin |

Roles are selected with the switcher at the bottom of the sidebar. `customer`
can search; `admin` can also ingest, tune, and view benchmarks.

## API reference

| Route | Role | Purpose |
| --- | --- | --- |
| `GET /health` | any | Liveness |
| `POST /search` | any | Retrieval. `mode`: `bm25`, `knn`, or `hybrid` |
| `GET /documents` | admin | Live document count and sample |
| `POST /documents` | admin | Start an ingest job, returns a job id |
| `GET /documents/jobs/{id}` | admin | Ingest progress, cost, and parameters |
| `GET /settings` | admin | `k`, index, embedding model, dimensions |
| `PUT /settings` | admin | Update retrieval settings |
| `GET /parameters` | admin | Current retrieval parameters |
| `GET /benchmarks` | admin | Latency, recall, and cost aggregates |
| `POST /benchmarks/run` | admin | Execute a benchmark run |
| `GET,POST /optimizer/*` | admin | Parameter optimization. Also requires `X-Tuner-Token` |

Role is sent as an `X-Role` header (`customer` or `admin`).

## Index shape

The backend expects the following mapping:

```
product_id   text
title        text
description  text
embedding    dense_vector   1024 dims, cosine similarity,
                            bbq_hnsw (m=16, ef_construction=100,
                            rescore_vector.oversample=3.0)
```

Retrieval fuses BM25 over `title` and `description` with kNN over `embedding`
using reciprocal rank fusion. Field names are defined in
`src/api/services/elastic.py`.
