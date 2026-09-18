"use client";

import ChartCard from "@/components/charts/ChartCard";
import LatencyStrip from "@/components/charts/LatencyStrip";
import MetricBars, { type BarDatum } from "@/components/charts/MetricBars";
import RankStrip from "@/components/charts/RankStrip";
import { formatMs, formatPercent, formatRatio, formatUsd } from "@/lib/format";
import type { BenchmarkRun } from "@/lib/types";

/** The comparison dashboard for one batch of runs — the same probes measured
 *  under each retrieval mode.
 *
 *  Only runs sharing a probe source belong on one plot. The ESCI probes are a
 *  product's own catalog text and the generated ones are what a shopper would
 *  type; putting both on a shared recall axis would compare two different
 *  difficulties and read as a quality difference that is not there. The caller
 *  is responsible for passing a comparable batch; this renders what it is given.
 */
export default function BenchmarkDashboard({ runs }: { runs: BenchmarkRun[] }) {
  if (runs.length === 0) return null;

  const k = runs[0].k;
  const labels = runs.map((run) => run.mode);

  const bars = (
    pick: (run: BenchmarkRun) => number | null,
    format: (value: number) => string
  ): BarDatum[] =>
    runs.map((run) => {
      const value = pick(run);
      return {
        label: run.mode,
        value: value === null ? Number.NaN : value,
        display: value === null ? "—" : format(value),
      };
    });

  const recall = bars(
    (run) => run.summary.recall_at_k,
    (value) => formatPercent(value)
  );
  const mrr = bars(
    (run) => run.summary.mrr,
    (value) => formatRatio(value)
  );
  const p95 = bars(
    (run) => run.summary.latency_ms.p95,
    (value) => formatMs(value)
  );
  const took = bars(
    (run) => run.summary.es_took_ms.mean,
    (value) => formatMs(value)
  );
  const throughput = bars(
    (run) => run.summary.throughput_qps,
    (value) => `${value.toFixed(1)} q/s`
  );
  const cost = bars(
    (run) => run.cost.priced_per_1k_queries_usd,
    (value) => formatUsd(value)
  );

  const table = (data: BarDatum[]) => data.map((datum) => [datum.label, datum.display]);
  // Recall and MRR are bounded fractions, so their scale is the bound, not the
  // largest value present — otherwise 0.667 would render as a full bar.
  const bounded = 1;

  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <ChartCard
          title={`recall@${k}`}
          unit="share of probes whose product was found"
          columns={["mode", `recall@${k}`]}
          rows={table(recall)}
          hint="Self-retrieval, not relevance: each probe has one known product, and this is how often it came back at all."
        >
          <MetricBars data={recall} max={bounded} emptyLabel="no ground truth" />
        </ChartCard>

        <ChartCard
          title="mrr"
          unit="1 / rank of the known product"
          columns={["mode", "mrr"]}
          rows={table(mrr)}
          hint="Recall says found; MRR says found how high. A product at rank 1 scores 1.0, at rank 10 scores 0.1."
        >
          <MetricBars data={mrr} max={bounded} emptyLabel="no ground truth" />
        </ChartCard>

        <ChartCard
          title="p95 latency"
          unit="client wall clock"
          columns={["mode", "p95"]}
          rows={table(p95)}
          hint="End to end from this machine, including transport. The tail, not the average — it is what a user feels."
        >
          <MetricBars data={p95} />
        </ChartCard>

        <ChartCard
          title="elasticsearch took"
          unit="mean, server-reported"
          columns={["mode", "mean took"]}
          rows={table(took)}
          hint="The cluster's own time. The gap between this and p95 latency is transport plus embedding."
        >
          <MetricBars data={took} />
        </ChartCard>

        <ChartCard
          title="throughput"
          unit="sequential, one client"
          columns={["mode", "throughput"]}
          rows={table(throughput)}
          hint="One query at a time, so this is a latency reciprocal — not a capacity figure for the cluster."
        >
          <MetricBars data={throughput} />
        </ChartCard>

        <ChartCard
          title="cost per 1k queries"
          unit="embedding, priced at the hosted rate"
          columns={["mode", "per 1k"]}
          rows={table(cost)}
          hint="Inference runs locally, so nothing was spent. This prices the same tokens at the hosted rate for comparison."
        >
          <MetricBars data={cost} />
        </ChartCard>
      </div>

      <ChartCard
        title="latency distribution"
        unit="min → max, markers at p50 and p95"
        columns={["mode", "min", "p50", "p95", "max"]}
        rows={runs.map((run) => [
          run.mode,
          formatMs(run.summary.latency_ms.min),
          formatMs(run.summary.latency_ms.p50),
          formatMs(run.summary.latency_ms.p95),
          formatMs(run.summary.latency_ms.max),
        ])}
        hint="A shared millisecond scale across modes. Two modes can share a mean and have very different tails."
      >
        <LatencyStrip
          rows={runs.map((run) => ({ label: run.mode, percentiles: run.summary.latency_ms }))}
        />
      </ChartCard>

      {runs.map((run) =>
        run.probes.length > 0 ? (
          <ChartCard
            key={run.run_id}
            title={`where the known product landed · ${run.mode}`}
            unit={`rank 1 to ${run.k}`}
            columns={["query", "rank"]}
            rows={run.probes
              .filter((probe) => probe.expected_product_id !== null)
              .map((probe) => [
                probe.query.length > 60 ? `${probe.query.slice(0, 60)}…` : probe.query,
                probe.found ? String(probe.rank) : "missed",
              ])}
            hint="What makes the recall number checkable: which probes failed, and how near the top the rest landed."
          >
            <RankStrip probes={run.probes} k={run.k} />
          </ChartCard>
        ) : null
      )}

      <p className="text-xs leading-relaxed text-muted-foreground">
        {labels.join(" · ")} measured back to back on the same probes,{" "}
        {runs[0].repeats > 0
          ? `${runs[0].repeats} repeats per probe with the median kept`
          : "replayed from the query log"}
        . {runs[0].ground_truth}.
      </p>
    </div>
  );
}
