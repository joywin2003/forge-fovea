# Setup

How to get FOVEA running from a fresh clone. Two processes: a FastAPI backend
and a Next.js frontend, talking to an Elasticsearch cluster that holds 1.2M
Amazon ESCI products.

```
browser  ->  Next.js :3000  ->  FastAPI :8000  ->  Elasticsearch :9200
                                     |
                                     +-> Amazon Bedrock (Claude)
```

## Prerequisites

| Need | Version | Notes |
| --- | --- | --- |
| Python | 3.10+ | The code uses `X \| None` type syntax. |
| Node.js | 18.17+ | Required by Next.js 14. |
| Elasticsearch | 8.x/9.x | Must be reachable, and see the licence note below. |

## 1. Environment variables

Copy the template and fill it in:

```bash
cp .env.example .env
```

The variables that actually matter to get started:

| Variable | Required for | Notes |
| --- | --- | --- |
| `ELASTICSEARCH_URL` | everything | e.g. `http://35.92.226.230:9200` |
| `ELASTICSEARCH_USER` / `_PASSWORD` | secured clusters | Or use `ELASTICSEARCH_API_KEY`. |
| `ELASTIC_INDEX` | search | `esci-products` |
| `AWS_BEARER_TOKEN_BEDROCK` | `/search/assist`, query generation | See the trap below. |
| `TUNER_TOKEN` | optimizer routes | Sent as `X-Tuner-Token`. Optional; unset = admin role only. |
| `CORS_ALLOW_ORIGINS` | non-local frontends | Comma-separated. `localhost:3000` is always allowed. |

> **Bedrock key trap.** A Bedrock API key starting `ABSK...` is a **bearer
> token**, not a SigV4 secret. It goes in `AWS_BEARER_TOKEN_BEDROCK`. Putting it
> in `AWS_SECRET_ACCESS_KEY` sends boto3 down the SigV4 path with no access key
> and fails with a confusing credentials error.

### The frontend env file is separate

Next.js only reads `.env` files from the app directory, so the frontend's API
base lives in `src/web/.env.local` — **not** the repo root `.env`. A
`NEXT_PUBLIC_*` value in the root file has no effect.

```bash
# src/web/.env.local
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
```

`NEXT_PUBLIC_*` values are **inlined at build time**, not read at runtime.
Changing this requires restarting `npm run dev`, or a rebuild in production —
setting the variable on a running server does nothing.

## 2. Backend

```bash
cd src/api
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip
.venv/bin/uvicorn main:app --reload --port 8000
```

Open http://localhost:8000/docs for the interactive API.

> **Searching needs two more packages.** `torch` and `sentence-transformers` are
> commented out in `requirements.txt` because they are a multi-GB install. Every
> route works without them *except* embedding a query the probe cache has not
> seen — which is most real searches. Live search returns **503** until you
> install them:
>
> ```bash
> .venv/bin/pip install torch sentence-transformers
> ```
>
> The first query after a restart then loads the encoder, which takes tens of
> seconds. Do not set a short client timeout.

## 3. Frontend

```bash
cd src/web
npm install
npm run dev        # http://localhost:3000
```

## 4. Verify

```bash
curl http://localhost:8000/health
curl -s -X POST http://localhost:8000/search \
  -H 'content-type: application/json' \
  -H 'X-Role: customer' \
  -d '{"query":"running shoes","mode":"hybrid"}'
```

A healthy hybrid response has non-empty `title` fields and top scores around
`0.03`. If titles are blank or scores sit near `0.016`, only one retrieval leg
is contributing — see troubleshooting.

Roles are mocked with an `X-Role` header. The switcher at the bottom of the nav
sets it: `customer` can search; `admin` can also ingest, benchmark, and run the
optimizer.

## 5. Elasticsearch licence

**Hybrid search needs a non-basic licence.** Retrieval fuses BM25 and kNN with
Reciprocal Rank Fusion, and RRF is a Platinum/Enterprise feature. On a basic
licence every hybrid query fails:

```
security_exception: current license is non-compliant for [Reciprocal Rank Fusion (RRF)]
```

Check, then start a trial:

```bash
curl http://$ES_HOST:9200/_license
curl http://$ES_HOST:9200/_license/trial_status
curl -X POST "http://$ES_HOST:9200/_license/start_trial?acknowledge=true"
```

A trial lasts **30 days and can only be started once per cluster**. When it
lapses, either use `knn` / `bm25` modes, or fuse the two result lists by
reciprocal rank in Python — the formula is `score = Σ 1/(60 + rank)`, and doing
it client-side needs no licence.

## Admin panel

At `/admin` with the role set to `admin`:

1. **upload** — ingest products
2. **parameters** — what the backend settled on
3. **retrieval settings** — `k`
4. **knn parameter optimizer** — Bayesian search for the best recall/latency
   configuration

The optimizer asks for a **tuner token**, matching `TUNER_TOKEN` on the API.
Leave it blank if that variable is unset. It is typed into the page rather than
baked into the build, because a `NEXT_PUBLIC_*` token would be readable by every
visitor and these routes hold cluster credentials.

Optimizer runs take minutes and issue thousands of real searches. The defaults
in the panel are demo-sized; the API's own defaults are larger and slower.
"Stop watching" only stops the browser waiting — the run continues server-side,
and a second concurrent run is rejected with a 409.

## Troubleshooting

**Blank titles, or hybrid scores near 0.016.** The BM25 leg is matching a field
the index does not map. Elasticsearch returns zero hits for an unmapped field
instead of erroring, so hybrid silently degrades to kNN-only. Check that your
mapping's text fields match `TEXT_FIELDS` in `src/api/services/elastic.py`.

**`503` on search, mentioning sentence-transformers.** Install `torch` and
`sentence-transformers` (see above).

**`403` mentioning RRF.** Licence — see section 5.

**CORS errors in the browser.** The API allows `localhost:3000` and
`127.0.0.1:3000` by default. Any other origin must be added to
`CORS_ALLOW_ORIGINS`.

**Frontend calls the wrong port.** `NEXT_PUBLIC_API_URL` falls back to
`http://localhost:8000` when `src/web/.env.local` is missing — and that file is
gitignored, so a fresh clone has no copy of it.

**`localhost` resolves to the wrong process.** On some Windows machines another
service holds a wildcard bind on `[::]:8000`. Browsers prefer `::1`, so use the
explicit IPv4 `127.0.0.1` instead of `localhost`.

**`npm run build` fails on lint.** Next runs ESLint during production builds.
`npx prettier --write src` fixes formatting errors; `npm run dev` is unaffected.

## Security notes

- `.env` is gitignored. `.env.example` is committed — keep real values out of it.
- If the cluster is on a public IP, restrict port 9200 to known addresses in the
  security group. Unauthenticated internet-facing Elasticsearch is scanned for
  and wiped by bots routinely.
- `ELASTICSEARCH_INSECURE=1` disables certificate verification. Fine against a
  local self-signed node; over the public internet it sends credentials in the
  clear.
