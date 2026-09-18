# kNN parameter optimizer

A FastAPI service. Give it an index; it returns the kNN parameters that give the most
recall for the least latency on *that* index — measured on your data, your segment
layout, this machine, not a rule of thumb.

It fits a regression model of recall and latency over the parameter space, optimizes on
the model, then **measures the parameters the model proposes**. The recommendation is
always a measured configuration; the regressor only decides where to spend measurements.

## Start it

```powershell
.\env\Scripts\python.exe .\final\app.py
```

That is the whole command. No credential prompt, no flags:

| Setting | Default | Override |
| --- | --- | --- |
| Password | `llvik9x=dooc6e*bVg0h` (this workstation's `elastic` user) | `--password`, or `ELASTICSEARCH_PASSWORD` |
| User | `elastic` | `--user`, or `ELASTICSEARCH_USER` |
| Cluster | `https://localhost:9200` | `--url`, or `ELASTICSEARCH_URL` |
| TLS verification | off, for the local self-signed certificate | `--verify-tls` (with `--ca-cert`) |
| Port | 8098, because `results/tune_service.py` usually holds 8099 | `--port`, or `OPTIMIZER_PORT` |

The password is a plaintext credential committed in this tree. That is deliberate for a
local single-node development cluster; rotate it if this tree is ever shared or
published.

Interactive docs at http://127.0.0.1:8098/docs. Set `TUNER_TOKEN` before starting to
require an `X-Tuner-Token` header on every call.

The process binds `127.0.0.1` and refuses any other address: it holds cluster
credentials and will issue thousands of searches on request. One optimization runs at
a time (a second gets `409`) because latency is half the objective and two overlapping
runs would each measure the other's load.

## Ask it for parameters

```powershell
curl.exe -s -X POST "http://127.0.0.1:8098/indices/esci-products-diskbbq/optimize" `
  -H 'Content-Type: application/json' -d '{\"k\":10,\"probe_queries\":8}'
```

Three ways to pose the question:

| Body | Question answered |
| --- | --- |
| `{}` | Where is the recall/latency frontier, and what is the best trade-off on it? |
| `{"target_recall": 0.95}` | Cheapest parameters that still reach recall@10 of 0.95 |
| `{"latency_budget_ms": 8}` | Most recall obtainable inside 8 ms |

Set both to constrain from both sides. **Start with `probe_queries: 8`** — the first run
on a 1.2M-document index has to build exhaustive ground truth, and that scan is the
expensive part. It is cached under `results/ground_truth_cache/`, so later runs skip it.

### Probe queries: what "recall" is measured against

Recall is only as meaningful as the queries it's measured with, and the default ones are
weak. `results/indexed_query_embeddings.npz` holds embeddings of *product text* — the
`query_text` column of `benchmark_examples.csv` is a product's own title, brand, colour
and bullets, not anything a person typed. That makes the benchmark **self-retrieval**:
the query sits almost on top of its target document, so nearly any parameter setting
recovers the true top-k. Measured recall saturates near 1.0 and the tuning result mostly
tells you how easy the task is.

Set `"generate_queries": true` to fix that. Claude on Amazon Bedrock rewrites each
product as the query a shopper would actually type, and the result is embedded with the
same model the index was built with, using the **query-side** prompt its asymmetric
encoder requires (`prompt_name="query"`; the document prompt would collapse relevance —
see [`queries.embed`](queries.py)).

```
10k Yellow Gold Last Supper Pendant for Men | Ice on Fire Jewelry | Yellow and White | …
  ->  "mens gold last supper pendant two tone"

NFL Dallas Cowboys Melamine Dinner Plate | Duck House | White | 10.5" melamine plate | …
  ->  "dallas cowboys dinner plate"
```

Generate them ahead of a run, or let the run do it:

```powershell
Invoke-RestMethod -Method Post -TimeoutSec 1800 -ContentType 'application/json' `
  -Uri "http://127.0.0.1:8098/queries/generate" -Body (@{ count = 24 } | ConvertTo-Json)

Invoke-RestMethod "http://127.0.0.1:8098/queries"     # review what it wrote
```

Queries and vectors are cached in `final/generated_probes.npz` and reused; pass
`refresh_queries` to regenerate. `query_cache` takes a path to your own `.npz` instead,
and `query_vectors` takes vectors inline — both must be 1024-dim and embedded with the
same model, or the measurement is meaningless.

New probe vectors mean new exact ground truth, so the first run with them pays for fresh
exhaustive scans. Defaults: `us.anthropic.claude-opus-4-5-20251101-v1:0` in `us-east-1`
(override with `generator_model` / `generator_region`). The Bedrock API key is baked in
alongside the Elasticsearch password — same caveat, rotate if this tree is shared.

### Parameters it tunes

Which knobs apply depends on the field's `index_options`; `GET /indices/{index}/profile`
lists them before anything is measured.

| Knob | Applies to | Range searched |
| --- | --- | --- |
| `num_candidates` | any ANN field | `max(k, 10)` … `max_num_candidates` (log scale) |
| `visit_policy.budget_multiplier` | DiskBBQ (`bbq_disk`) | 0.1 … 3.0 |
| `rescore_vector.oversample` | quantized fields | 1.0 … 6.0 |

All three raise recall and cost together, which is what makes the surface regular
enough to model. `num_candidates` is searched in log space because doubling it is the
meaningful step, not adding 100.

Requests carrying `visit_policy` also send `visit_percentage: 0`. A positive explicit
*or mapping-default* percentage bypasses the automatic per-segment formula the policy
scales, so without the zero the budget knob can silently do nothing — and the regressor
would learn a flat, wrong response for it. The knob needs this local source build; it
does not exist on stock Elasticsearch 9.2.

## How it finds the parameters

1. **Design** — a Sobol (space-filling) sample of the knob box plus its corners. With
   roughly a dozen points you cannot afford the clumping a random sample gives you.
2. **Measure** — recall@k against exhaustive `script_score` ground truth, and server
   `took`, for each design point. One configuration costs
   `probe_queries x (warmup + repeats)` searches.
3. **Fit** — two regression surfaces, recall and `log1p(latency)`. A **Gaussian process**
   (Matérn 5/2 + white noise) by default, which interpolates from few points and returns
   a real posterior standard deviation; **monotonic gradient boosting** once enough
   points have accumulated, with every knob constrained non-decreasing, which keeps
   extrapolation sane. `"model": "gp" | "gbt" | "auto"`.
4. **Optimize** — predict over a few thousand grid points (two `predict` calls, free)
   and read off the constrained optimum and the frontier. Constraints use the
   *pessimistic* end of each band — 10th-percentile recall, 90th-percentile latency — so
   the optimizer cannot win by being uncertain. Without that it reliably picks the point
   where the model is most wrong.
5. **Verify** — measure the top proposals plus one high-uncertainty point near the
   interesting region, refit, repeat (`rounds`). A proposal that measures worse than
   predicted both loses and teaches the surface where the boundary really is.

Every verified point appears in `verification` with its prediction next to its
measurement, so the model's accuracy is visible rather than asserted. `model.recall.mae`
and `model.verdict` are held-out cross-validated error: if recall MAE is 0.08, the
frontier away from the measured points is not worth much, and it will say so.

Measured rows are stored per index under `final/measurements/`, keyed by the
measurement contract (index, field, k, probe vectors, repeat counts). A second run
seeds the model with them and skips most of the design stage. Rows from a different
contract are never mixed in — recall against different probes is a different number.

## Response

`recommended` is the measured configuration to use, with `recommendation_reason` saying
why it won, and `example_query` giving a paste-ready `_search` body. `baseline` is the
same index at `num_candidates: 100` with mapping defaults, and `speedup_vs_baseline`
compares the two. `measured_pareto` is the measured frontier — the actual menu of
trade-offs — and `predicted_pareto` is the model's interpolation of it.

Watch `recall_p10` alongside `recall_mean`: a mean of 0.96 with a p10 of 0.70 means a
tenth of queries get a visibly worse result page, and optimizing the mean alone will
happily choose that.

The baseline is measured for comparison but is not a training point or a candidate: it
leaves the optional knobs out of the request, so its position in the knob space is
whatever the mapping defaults to — unknown, and therefore not encodable as a feature.

## Other endpoints

| Route | Purpose |
| --- | --- |
| `GET /health` | Liveness, and whether a run is in progress |
| `GET /indices/{index}/profile` | Vector field, dims, similarity, doc count, segment geometry, tunable knobs |
| `POST /indices/{index}/predict` | Predicted recall and latency for arbitrary configurations, no searches |
| `GET /indices/{index}/model` | Cross-validated accuracy of the fitted surfaces and their training rows |
| `POST /queries/generate` | Rewrite products as realistic shopper queries via Bedrock, embed and cache them |
| `GET /queries` | The cached generated queries |
| `GET /indices/{index}/example-query` | A paste-ready `_search` body for one configuration |
| `DELETE /indices/{index}/measurements` | Discard stored rows (after a reindex, merge, or hardware change) |

`predict` and `model` need a model in memory, so `optimize` has to have run since the
process started; they return `404` otherwise.

## What this does not tell you

- **Recall is not relevance.** Ground truth is exhaustive vector search, not the ESCI
  judgements. Parameters at 0.95 recall can still rank poorly for shoppers if the
  embedding is the weak link; conversely some recall loss costs no relevance at all.
- **Latency is server `took` on one loaded single-node workstation.** It compares
  configurations measured back to back. It is not a capacity or production estimate, and
  a difference smaller than `took_stdev_ms` is noise.
- **Probe vectors harvested from documents are easier than real user queries**, so recall
  measured that way runs optimistic. Pass `query_vectors` when you have real ones; the
  saved ESCI query embeddings are used automatically when the dimensions match.
- **`predicted_pareto` away from the verified region is interpolation.** The verification
  rounds sharpen the surface at the optimum, not globally. Raise `design_points` for a
  frontier you intend to trust end to end.

## Layout

| File | Contents |
| --- | --- |
| [app.py](app.py) | FastAPI app, request validation, auth, run lock, CLI |
| [optimize.py](optimize.py) | The design → fit → optimize → verify loop, frontier and knee |
| [surrogate.py](surrogate.py) | The two regression surfaces and their diagnostics |
| [space.py](space.py) | Which knobs exist per index, encoding, request bodies |
| [measure.py](measure.py) | Recall and latency for one configuration |
| [store.py](store.py) | Measured rows on disk, keyed by measurement contract |
| [queries.py](queries.py) | Bedrock query generation and query-side embedding |
| [engine.py](engine.py) | Bridge to the measurement primitives in [../results/tuner.py](../results/tuner.py) |
| [MATH.md](MATH.md) | The maths: estimators, kernels, uncertainty bounds, Pareto sweep, knee, acquisition |

Mapping introspection, probe collection, and the cached exhaustive ground-truth scan are
reused from `results/tuner.py` rather than reimplemented. The staged coordinate search in
[../results/TUNER.md](../results/TUNER.md) remains a reasonable alternative: it measures
more points and models nothing, so it needs no regression surface to be trusted — but it
can only report configurations it actually visited.
