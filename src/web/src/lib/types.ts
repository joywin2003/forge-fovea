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

export type SearchResponse = {
  query: string;
  answer: string;
  results: SearchResult[];
  took_ms: number;
  k: number;
};

export type Product = {
  product_id: string;
  title: string;
  description: string;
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
