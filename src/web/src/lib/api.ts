import type {
  BenchmarkRun,
  BenchmarkRunRequest,
  CostStorageReport,
  DocumentsResponse,
  Health,
  IngestAccepted,
  JobStatus,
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
  options: { role: Role; method?: string; body?: unknown; signal?: AbortSignal } = {
    role: "customer",
  }
): Promise<T> {
  const { role, method = "GET", body, signal } = options;

  const response = await fetch(`${BASE}${path}`, {
    method,
    signal,
    headers: {
      // Mock RBAC. Becomes an Authorization bearer token when JWT lands.
      "X-Role": role,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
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

export const api = {
  health: () => request<Health>("/health", { role: "customer" }),

  /** K is decided server-side from settings, so the caller only sends a query.
   *  The first search after an API restart loads the embedding model and can
   *  take half a minute; callers should not impose a short timeout. */
  search: (role: Role, query: string, mode: RetrievalMode = "hybrid", signal?: AbortSignal) =>
    request<SearchResponse>("/search", { role, method: "POST", body: { query, mode }, signal }),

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
};
