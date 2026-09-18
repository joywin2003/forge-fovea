import type {
  AssistResponse,
  BenchmarkRun,
  BenchmarkRunRequest,
  CostStorageReport,
  DocumentsResponse,
  Health,
  IngestAccepted,
  JobStatus,
  OptimizeRequest,
  OptimizeResult,
  OptimizerHealth,
  OptimizerProfile,
  ParametersResponse,
  Product,
  RecentQuery,
  RetrievalMode,
  Role,
  SearchResponse,
  Settings,
} from "./types";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(
  path: string,
  options: {
    role: Role;
    method?: string;
    body?: unknown;
    signal?: AbortSignal;
    headers?: Record<string, string>;
  } = {
    role: "customer",
  }
): Promise<T> {
  const { role, method = "GET", body, signal, headers: extraHeaders } = options;

  const response = await fetch(`${BASE}${path}`, {
    method,
    signal,
    headers: {
      // Mock RBAC. Becomes an Authorization bearer token when JWT lands.
      "X-Role": role,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...extraHeaders,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (!response.ok) {
    // FastAPI puts the reason in `detail`; fall back to the status text when a
    // proxy or a crash means there is no JSON body at all.
    const detail = await response
      .json()
      .then((payload) => payload?.detail)
      .catch(() => null);
    throw new ApiError(response.status, detail ?? response.statusText);
  }

  return response.json() as Promise<T>;
}

/** Omit the header entirely when no token is set: TUNER_TOKEN is optional
 *  server-side, and sending an empty string would fail the equality check that
 *  an unset token skips. */
function tuner(token: string): Record<string, string> {
  return token ? { "X-Tuner-Token": token } : {};
}

export const api = {
  health: () => request<Health>("/health", { role: "customer" }),

  /** K is decided server-side from settings, so the caller only sends a query.
   *  The first search after an API restart loads the embedding model and can
   *  take half a minute; callers should not impose a short timeout. */
  search: (role: Role, query: string, mode: RetrievalMode = "hybrid", signal?: AbortSignal) =>
    request<SearchResponse>("/search", { role, method: "POST", body: { query, mode }, signal }),

  /** Search, then summarise the results and pitch each product, with Claude on
   *  Bedrock over the indexed text. Slower than `search` by one model call, so
   *  call it alongside the results rather than blocking them on it. */
  assist: (role: Role, query: string, mode: RetrievalMode = "hybrid", signal?: AbortSignal) =>
    request<AssistResponse>("/search/assist", {
      role,
      method: "POST",
      body: { query, mode },
      signal,
    }),

  documents: (role: Role) => request<DocumentsResponse>("/documents", { role }),

  startIngest: (role: Role, documents: Product[]) =>
    request<IngestAccepted>("/documents", { role, method: "POST", body: { documents } }),

  job: (role: Role, jobId: string) => request<JobStatus>(`/documents/jobs/${jobId}`, { role }),

  parameters: (role: Role) => request<ParametersResponse>("/parameters", { role }),

  settings: (role: Role) => request<Settings>("/settings", { role }),

  updateSettings: (role: Role, k: number) =>
    request<Settings>("/settings", { role, method: "PUT", body: { k } }),

  // --- benchmarks, admin only ---

  benchmarks: (role: Role, limit = 20) =>
    request<{ runs: BenchmarkRun[] }>(`/benchmarks?limit=${limit}`, { role }),

  benchmarkRun: (role: Role, runId: string) =>
    request<BenchmarkRun>(`/benchmarks/${runId}`, { role }),

  /** Issues real searches against the live index; a large run takes minutes. */
  runBenchmark: (role: Role, body: Partial<BenchmarkRunRequest>, signal?: AbortSignal) =>
    request<{ runs: BenchmarkRun[] }>("/benchmarks/run", {
      role,
      method: "POST",
      body,
      signal,
    }),

  costs: (role: Role) => request<CostStorageReport>("/benchmarks/costs", { role }),

  recentQueries: (role: Role, limit = 20) =>
    request<RecentQuery[]>(`/benchmarks/queries?limit=${limit}`, { role }),

  // --- optimizer, admin only ---
  //
  // These routes hold cluster credentials and issue thousands of searches, so
  // they sit behind X-Tuner-Token as well as the admin role. The token is
  // passed in per call rather than read from a NEXT_PUBLIC_* variable on
  // purpose: anything with that prefix is inlined into the client bundle and
  // readable by every visitor, which would defeat the point of the guard.

  optimizerHealth: (role: Role, token: string) =>
    request<OptimizerHealth>("/optimizer/health", { role, headers: tuner(token) }),

  optimizerProfile: (role: Role, token: string, index: string) =>
    request<OptimizerProfile>(`/optimizer/indices/${encodeURIComponent(index)}/profile`, {
      role,
      headers: tuner(token),
    }),

  /** Minutes of real searches against the live cluster. Deliberately has no
   *  timeout; the caller should reflect progress instead of racing it. The API
   *  answers 409 if a run is already in flight, because overlapping runs
   *  corrupt each other's latency measurements. */
  runOptimize: (
    role: Role,
    token: string,
    index: string,
    body: Partial<OptimizeRequest>,
    signal?: AbortSignal
  ) =>
    request<OptimizeResult>(`/optimizer/indices/${encodeURIComponent(index)}/optimize`, {
      role,
      method: "POST",
      body,
      signal,
      headers: tuner(token),
    }),

  forgetMeasurements: (role: Role, token: string, index: string) =>
    request<{ index: string; field: string; removed: number }>(
      `/optimizer/indices/${encodeURIComponent(index)}/measurements`,
      { role, method: "DELETE", headers: tuner(token) }
    ),
};
