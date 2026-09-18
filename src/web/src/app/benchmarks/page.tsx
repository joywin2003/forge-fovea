"use client";

import { useCallback, useEffect, useState } from "react";
import BenchmarkControls, { type RunConfig } from "@/components/BenchmarkControls";
import BenchmarkDashboard from "@/components/BenchmarkDashboard";
import BenchmarkRunCard from "@/components/BenchmarkRunCard";
import EmptyState from "@/components/EmptyState";
import PageHeader from "@/components/PageHeader";
import Section, { Container } from "@/components/Section";
import StatRow from "@/components/StatRow";
import ChartCard from "@/components/charts/ChartCard";
import RunTrend, { trendRows } from "@/components/charts/RunTrend";
import { api, ApiError } from "@/lib/api";
import { comparableBatches } from "@/lib/batches";
import { formatBytes, formatInt, formatMs, formatTimestamp, formatUsd } from "@/lib/format";
import { useRole } from "@/lib/role";
import type { BenchmarkRun, CostStorageReport, RecentQuery } from "@/lib/types";

export default function BenchmarksPage() {
  const { role } = useRole();
  const [costs, setCosts] = useState<CostStorageReport | null>(null);
  const [history, setHistory] = useState<BenchmarkRun[]>([]);
  const [fresh, setFresh] = useState<BenchmarkRun[]>([]);
  const [recent, setRecent] = useState<RecentQuery[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (role !== "admin") return;
    try {
      const [nextCosts, nextHistory, nextRecent] = await Promise.all([
        api.costs(role),
        api.benchmarks(role),
        api.recentQueries(role, 10),
      ]);
      setCosts(nextCosts);
      setHistory(nextHistory.runs);
      setRecent(nextRecent);
      setError(null);
    } catch (failure) {
      setError(
        failure instanceof ApiError
          ? failure.message
          : "Could not reach the API. Is uvicorn running on :8001?"
      );
    }
  }, [role]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function run(config: RunConfig) {
    setRunning(true);
    setError(null);
    try {
      // The fresh runs are kept separately and shown first: they carry their
      // per-probe detail, which the history list deliberately omits.
      const response = await api.runBenchmark(role, config);
      setFresh(response.runs);
      await refresh();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "The benchmark did not complete.");
    } finally {
      setRunning(false);
    }
  }

  if (role !== "admin") {
    return (
      <Container className="max-w-[64rem] pb-28 md:pb-16">
        <PageHeader eyebrow="measurement · admin" title="Benchmarks" />
        <div className="pt-6">
          <EmptyState
            title="admin only"
            body="Switch the role at the bottom of the nav to admin to see this page."
          />
        </div>
      </Container>
    );
  }

  const storage = costs?.storage;
  const traffic = costs?.traffic;
  // Fresh runs first, then history with the fresh ones filtered out so a run
  // does not appear twice the moment it finishes.
  const freshIds = new Set(fresh.map((entry) => entry.run_id));
  const past = history.filter((entry) => !freshIds.has(entry.run_id));
  // What the dashboard charts. Only ever one probe source at a time: the ESCI
  // probes are a product's own catalog text and the generated ones are what a
  // shopper would type, so charting both against a shared recall axis would
  // show a difficulty gap as if it were a quality difference.
  const batches = comparableBatches(history);
  const charted = fresh.length > 0 ? fresh : (batches[0] ?? []);
  // The trend only plots batches the current one can honestly be compared with,
  // and only enough of them to stay legible on one axis.
  const trend =
    charted.length > 0
      ? batches
          .filter(
            (batch) =>
              batch[0].probe_source === charted[0].probe_source && batch[0].k === charted[0].k
          )
          .slice(0, 12)
      : [];

  // Section numbers are assigned in render order rather than hard-coded: the
  // dashboard and the trend both drop out when there is nothing measured yet,
  // and a gap in the sequence reads as a missing section.
  let counter = 0;
  const step = () => String(++counter).padStart(2, "0");

  return (
    <Container className="max-w-[64rem] pb-28 md:pb-16">
      <div id="content">
        <PageHeader eyebrow="measurement · admin" title="Benchmarks" />
      </div>

      <div className="pt-6">
        <StatRow
          stats={[
            { label: "documents", value: storage ? formatInt(storage.documents) : "—" },
            { label: "index size", value: storage ? formatBytes(storage.size_bytes) : "—" },
            {
              label: "cost / query",
              value: traffic?.priced_per_query_usd ? formatUsd(traffic.priced_per_query_usd) : "—",
            },
            { label: "p95 latency", value: formatMs(traffic?.p95_latency_ms) },
          ]}
        />
      </div>

      {error && <p className="pt-4 text-sm text-muted-foreground">{error}</p>}

      <Section index={step()} title="run a measurement">
        <BenchmarkControls running={running} onRun={(config) => void run(config)} />
        {running && (
          <p className="meta mt-3 animate-pulse">
            issuing searches against the live index — this holds until every probe is measured
          </p>
        )}
      </Section>

      {charted.length > 0 && (
        <Section
          index={step()}
          title={
            fresh.length > 0
              ? `this run · ${charted[0].probe_source} probes`
              : `latest comparison · ${charted[0].probe_source} probes`
          }
        >
          <BenchmarkDashboard runs={charted} />
        </Section>
      )}

      {trend.length > 1 && (
        <Section index={step()} title={`across runs · ${charted[0].probe_source} probes`}>
          <div className="grid gap-3 sm:grid-cols-2">
            <ChartCard
              title="p95 latency over time"
              unit="oldest run on the left"
              {...trendRows(trend, "p95")}
              hint="Whether a single run's gap between modes is real. If a mode's line wanders by more than the distance between the lines, the distance is not a finding yet."
            >
              <RunTrend batches={trend} metric="p95" />
            </ChartCard>

            <ChartCard
              title={`recall@${charted[0].k} over time`}
              unit="oldest run on the left"
              {...trendRows(trend, "recall")}
              hint="Recall should barely move between runs on the same probes and the same index — it is the same documents and the same queries. A step here means something about the index changed."
            >
              <RunTrend batches={trend} metric="recall" />
            </ChartCard>
          </div>
        </Section>
      )}

      <Section index={step()} title="index and traffic">
        {costs ? (
          <div className="card-surface flex flex-col gap-3 px-4 py-4">
            <Row label="index" value={costs.storage.index} />
            <Row
              label="cluster"
              value={`${costs.cluster.cluster} · ${costs.cluster.version} · ${costs.cluster.url}`}
            />
            <Row
              label="storage"
              value={`${formatBytes(costs.storage.size_bytes)} · ${formatInt(
                Math.round(costs.storage.bytes_per_document)
              )} B/doc`}
            />
            <Row
              label="encoder"
              value={`${costs.embedding.model} · ${costs.embedding.dims}d · ${
                costs.embedding.loaded
                  ? `loaded in ${formatMs(costs.embedding.load_ms)}`
                  : "not loaded yet (first query pays ~30s)"
              }`}
            />
            <Row
              label="live traffic"
              value={`${formatInt(costs.traffic.queries)} queries · mean ${formatMs(
                costs.traffic.mean_latency_ms
              )} · p95 ${formatMs(costs.traffic.p95_latency_ms)} · ${formatUsd(
                costs.traffic.priced_total_usd
              )} priced`}
            />
            <Row
              label="benchmark traffic"
              value={`${formatInt(costs.benchmark_traffic.queries)} queries · mean ${formatMs(
                costs.benchmark_traffic.mean_latency_ms
              )} · ${formatUsd(costs.benchmark_traffic.priced_total_usd)} priced`}
            />
            <Row label="query log" value={formatBytes(costs.log_size_bytes)} />
            <p className="border-t border-line pt-3 text-xs leading-relaxed text-muted-foreground">
              Embedding runs locally, so nothing is actually spent. Costs are the same tokens priced
              at the hosted rate, which is the figure to compare against a managed vector service.
            </p>
          </div>
        ) : (
          <EmptyState title="no reading yet" body="Waiting on the API for index and cost state." />
        )}
      </Section>

      <Section index={step()} title="past runs">
        {past.length > 0 ? (
          <div className="flex flex-col gap-3">
            {past.map((entry) => (
              <PastRun key={entry.run_id} run={entry} role={role} />
            ))}
          </div>
        ) : (
          <EmptyState
            title="nothing measured yet"
            body="Runs are rebuilt from the SQLite query log, so they survive an API restart."
          />
        )}
      </Section>

      <Section index={step()} title="recent live searches">
        {recent.length > 0 ? (
          <div className="card-surface flex flex-col divide-y divide-line">
            {recent.map((entry, index) => (
              <div
                key={`${entry.ts}-${index}`}
                className="flex flex-wrap items-baseline gap-x-3 py-2"
              >
                <span className="meta w-36 shrink-0">{formatTimestamp(entry.ts)}</span>
                <span className="flex-1 truncate text-sm">{entry.query}</span>
                <span className="meta shrink-0">
                  {entry.mode} · {entry.hit_count} hits · {formatMs(entry.latency_ms)} ·{" "}
                  {formatUsd(entry.cost_usd ?? 0)}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <EmptyState
            title="no searches yet"
            body="Every query the Search page answers is logged here with its latency and cost."
          />
        )}
      </Section>
    </Container>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-wrap items-baseline gap-x-3">
      <span className="meta w-36 shrink-0">{label}</span>
      <span className="flex-1 break-all font-mono text-xs tabular-nums">{value}</span>
    </div>
  );
}

/** History rows arrive without per-probe detail — hydrating every run's product
 *  titles would be dozens of cluster calls to render a list — so the detail is
 *  fetched only when one is expanded. */
function PastRun({ run, role }: { run: BenchmarkRun; role: "admin" | "customer" }) {
  const [detail, setDetail] = useState<BenchmarkRun | null>(null);
  const [loading, setLoading] = useState(false);

  async function load() {
    if (detail || loading) return;
    setLoading(true);
    try {
      setDetail(await api.benchmarkRun(role, run.run_id));
    } catch {
      // Leave the summary rendered; the detail is an enhancement, not the point.
    } finally {
      setLoading(false);
    }
  }

  return (
    <div onMouseEnter={() => void load()} onFocus={() => void load()}>
      <BenchmarkRunCard run={detail ?? run} />
    </div>
  );
}
