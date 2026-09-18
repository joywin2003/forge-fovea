/** Mirrored by hand from `api/models.py`. These can drift; generating them
 *  from the OpenAPI schema is the fix if that becomes a problem. */

export type Role = "admin" | "customer";

export type JobState = "queued" | "running" | "complete" | "failed";
export type JobStage = "embedding" | "indexing" | "tuning";

export type Health = {
  status: "ok";
  version: string;
};

export type SearchResult = {
  product_id: string;
  title: string;
  description: string;
  score: number;
};

export type RetrievalMode = "hybrid" | "knn" | "bm25";

/** What answering one query cost. `cost_usd` is priced at the hosted embedding
 *  rate — inference is local, so nothing was actually spent. */
export type RetrievalDetail = {
  mode: RetrievalMode;
  index: string;
  num_candidates: number;
  es_took_ms: number;
  embed_ms: number;
  embed_tokens: number;
  cost_usd: number;
  cached_vector: boolean;
  embedding_model: string;
};

export type SearchResponse = {
  query: string;
  answer: string;
  results: SearchResult[];
  took_ms: number;
  k: number;
  retrieval: RetrievalDetail | null;
};

export type Product = {
  product_id: string;
  title: string;
  description: string;
};

export type OptimizerHealth = {
  status: string;
  service: string;
  elasticsearch: string;
  configured: boolean;
  // True while a run is in flight. The API rejects a second run with 409.
  busy: boolean;
  fitted_models: string[];
};

export type OptimizerKnob = {
  name: string;
  [key: string]: unknown;
};

export type OptimizerProfile = {
  index: string;
  field: string;
  dims?: number;
  tunable_knobs: OptimizerKnob[];
  [key: string]: unknown;
};

export type OptimizeRequest = {
  k: number;
  probe_queries: number;
  target_recall: number | null;
  latency_budget_ms: number | null;
  max_measurements: number;
  design_points: number;
  rounds: number;
  generate_queries: boolean;
};

export type OptimizerPoint = {
  config: Record<string, number>;
  recall_mean: number;
  took_mean_ms: number;
  took_p90_ms: number;
  samples: number;
};

export type OptimizeResult = {
  index: string;
  field: string;
  k: number;
  objective: string;
  objective_met: boolean;
  recommended: OptimizerPoint | null;
  recommendation_reason: string;
  baseline: OptimizerPoint | null;
  speedup_vs_baseline: number | null;
  recall_gain_vs_baseline: number | null;
  measured_pareto: OptimizerPoint[];
  model: { verdict: string; seeded_from_store: number; refits: number };
  configs_measured: number;
  searches_issued: number;
  stopped_early: boolean;
  elapsed_seconds: number;
  caveats: string[];
};

export type AssistProduct = {
  product_id: string;
  title: string;
  // Computed from the ASIN, so always present. Not a liveness check: ESCI is a
  // 2022 snapshot and some listings are gone.
  url: string;
  // One selling line. Empty when the model omitted this product.
  pitch: string;
};

export type AssistResponse = {
  query: string;
  explanation: string;
  products: AssistProduct[];
  best_product_id: string | null;
  best_reason: string;
  took_ms: number;
};

export type DocumentsResponse = {
  count: number;
  sample: Product[];
  embedding_model: string;
  dims: number;
  total_cost_usd: number;
};

export type IngestAccepted = {
  job_id: string;
  status: JobState;
};

export type JobCost = {
  tokens: number;
  usd: number;
  model: string;
  usd_per_1k: number;
};

export type JobStatus = {
  job_id: string;
  status: JobState;
  stage: JobStage | null;
  progress: number;
  embedded: number;
  failed: number;
  took_ms: number | null;
  cost: JobCost | null;
  parameters: Record<string, unknown> | null;
  error: string | null;
};

export type ParametersResponse = {
  parameters: Record<string, unknown>;
  tuned_at: string | null;
  tuned_from_job: string | null;
};

export type Settings = {
  k: number;
  embedding_model: string;
  dims: number;
  index: string;
};

// --- benchmarks ------------------------------------------------------------

export type ProbeSource = "generated" | "esci" | "custom";

export type LatencyPercentiles = {
  min: number;
  mean: number;
  p50: number;
  p90: number;
  p95: number;
  p99: number;
  max: number;
  stdev: number;
};

export type ProbeHit = {
  rank: number;
  product_id: string;
  title: string;
  score: number;
  /** The probe's ground-truth product, so a result list reads as pass or fail. */
  is_expected: boolean;
};

export type BenchmarkProbe = {
  query: string;
  expected_product_id: string | null;
  hits: ProbeHit[];
  rank: number | null;
  found: boolean;
  latency_ms: number;
  es_took_ms: number;
  cost_usd: number;
  error: string | null;
};

export type CostReport = {
  priced_total_usd: number;
  priced_per_query_usd: number;
  priced_per_1k_queries_usd: number;
  embed_tokens: number;
  usd_per_1k_tokens: number;
  model: string;
  basis: string;
  measured_queries: number;
};

export type BenchmarkSummary = {
  queries: number;
  measured: number;
  failures: number;
  latency_ms: LatencyPercentiles;
  es_took_ms: LatencyPercentiles;
  throughput_qps: number;
  /** null when no probe had ground truth: unmeasurable, which is not zero. */
  recall_at_k: number | null;
  mrr: number | null;
  mean_hits: number;
  scored_queries: number;
};

export type BenchmarkRun = {
  run_id: string;
  started_at: string;
  finished_at: string;
  index: string;
  mode: RetrievalMode;
  k: number;
  num_candidates: number;
  probe_source: string;
  repeats: number;
  warmup: number;
  embedding_model: string;
  wall_seconds: number;
  summary: BenchmarkSummary;
  cost: CostReport;
  probes: BenchmarkProbe[];
  ground_truth: string;
};

export type BenchmarkRunRequest = {
  probe_source: ProbeSource;
  probe_count: number;
  queries?: string[] | null;
  modes: RetrievalMode[];
  k: number;
  num_candidates: number;
  repeats: number;
  warmup: number;
  include_probes: boolean;
};

export type IndexStorage = {
  index: string;
  documents: number;
  deleted: number;
  size_bytes: number;
  bytes_per_document: number;
};

export type TrafficStats = {
  queries: number;
  mean_latency_ms: number | null;
  p95_latency_ms: number | null;
  mean_took_ms: number | null;
  mean_embed_ms: number | null;
  priced_total_usd: number;
  priced_per_query_usd: number | null;
  embed_tokens: number;
  first_ts: string | null;
  last_ts: string | null;
};

export type CostStorageReport = {
  storage: IndexStorage;
  traffic: TrafficStats;
  benchmark_traffic: TrafficStats;
  log_size_bytes: number;
  embedding: {
    model: string;
    dims: number;
    loaded: boolean;
    load_ms: number | null;
    cached_queries: number;
  };
  cluster: { cluster: string; version: string; url: string };
};

export type RecentQuery = {
  ts: string;
  query: string;
  mode: string;
  k: number;
  hit_count: number;
  latency_ms: number;
  es_took_ms: number | null;
  embed_ms: number | null;
  cost_usd: number | null;
  error: string | null;
};
