"use client";

import BenchmarkVerdict from "@/components/BenchmarkVerdict";
import ModeExplainer from "@/components/ModeExplainer";
import ChartCard from "@/components/charts/ChartCard";
import LatencyCurve from "@/components/charts/LatencyCurve";
import ModeBars, { type ModeDatum } from "@/components/charts/ModeBars";
import RankDonuts from "@/components/charts/RankDonuts";
import RankStrip from "@/components/charts/RankStrip";
import TradeoffScatter from "@/components/charts/TradeoffScatter";
import { formatMs, formatPercent, formatRatio, formatUsd } from "@/lib/format";
import { MODES, RANK_BUCKETS, rankBucket } from "@/lib/modes";
import type { BenchmarkRun } from "@/lib/types";

/** The comparison dashboard for one batch of runs — the same probes measured
 *  under each retrieval mode.
 *
 *  It is ordered as an argument rather than as a gallery: the reading first,
 *  then what the three modes are, then the two metrics that decide between them
 *  (quality, latency), then the trade-off between those two on one plot, then
 *  the per-probe evidence that makes the recall number checkable. The secondary
 *  metrics — throughput, cost, the cluster's own time — sit after the decision,
 *  because none of them has ever changed it.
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

  const series = (
    pick: (run: BenchmarkRun) => number | null,
    format: (value: number) => string
  ): ModeDatum[] =>
    runs.map((run) => {
      const value = pick(run);
      return {
        mode: run.mode,
        value,
        display: value === null ? "—" : format(value),
      };
    });

  const recall = series(
    (run) => run.summary.recall_at_k,
    (value) => formatPercent(value)
  );
  const mrr = series(
    (run) => run.summary.mrr,
    (value) => formatRatio(value)
  );
  const p95 = series(
    (run) => run.summary.latency_ms.p95,
    (value) => formatMs(value)
  );
  const took = series(
    (run) => run.summary.es_took_ms.mean,
    (value) => formatMs(value)
  );
  const throughput = series(
    (run) => run.summary.throughput_qps,
    (value) => `${value.toFixed(1)} q/s`
  );
  const cost = series(
    (run) => run.cost.priced_per_1k_queries_usd,
    (value) => formatUsd(value)
  );

  const table = (data: ModeDatum[]) =>
    data.map((datum) => [MODES[datum.mode].label, datum.display]);
  // Recall and MRR are bounded fractions, so their scale is the bound, not the
  // largest value present — otherwise 0.667 would render as a full bar.
  const bounded = 1;

  return (
    <div className="flex flex-col gap-3">
      <BenchmarkVerdict runs={runs} />
      <ModeExplainer runs={runs} />

      <div className="grid gap-3 sm:grid-cols-2">
        <ChartCard
          title={`recall@${k}`}
          unit="share of probes whose product was found"
          columns={["mode", `recall@${k}`]}
          rows={table(recall)}
          hint="Self-retrieval, not relevance: each probe has one known product, and this is how often it came back at all."
        >
          <ModeBars data={recall} max={bounded} emptyLabel="no ground truth" />
        </ChartCard>

        <ChartCard
          title="mrr"
          unit="1 / rank of the known product"
          columns={["mode", "mrr"]}
          rows={table(mrr)}
          hint="Recall says found; MRR says found how high. A product at rank 1 scores 1.0, at rank 10 scores 0.1."
        >
          <ModeBars data={mrr} max={bounded} emptyLabel="no ground truth" />
        </ChartCard>
      </div>

      <ChartCard
        title="latency distribution"
        unit="client wall clock, per percentile"
        columns={["mode", "p50", "p90", "p95", "p99", "max"]}
        rows={runs.map((run) => [
          MODES[run.mode].label,
          formatMs(run.summary.latency_ms.p50),
          formatMs(run.summary.latency_ms.p90),
          formatMs(run.summary.latency_ms.p95),
          formatMs(run.summary.latency_ms.p99),
          formatMs(run.summary.latency_ms.max),
        ])}
        hint="Read the slope, not the height: a flat line is a mode that behaves the same for everyone, and a line that kicks up at the right is one that is occasionally slow."
      >
        <LatencyCurve runs={runs} />
      </ChartCard>

      <ChartCard
        title="quality against speed"
        unit={`recall@${k} vs p95 latency`}
        columns={["mode", `recall@${k}`, "p95"]}
        rows={runs.map((run) => [
          MODES[run.mode].label,
          formatPercent(run.summary.recall_at_k),
          formatMs(run.summary.latency_ms.p95),
        ])}
        hint="Up is better, left is faster. A point at the top-right is accuracy being paid for in milliseconds — this is the chart that picks a mode."
      >
        <TradeoffScatter runs={runs} />
      </ChartCard>

      <ChartCard
        title="where the answers landed"
        unit={`share of scored probes, rank 1 to ${k}`}
        columns={["mode", ...RANK_BUCKETS.map((bucket) => bucket.label)]}
        rows={runs.map((run) => {
          const counts = bucketCounts(run);
          return [
            MODES[run.mode].label,
            ...RANK_BUCKETS.map((bucket) => String(counts[bucket.key] ?? 0)),
          ];
        })}
        hint="Recall counts rank 1 and rank 9 as the same event; a shopper does not. Two modes with identical recall can look completely different here."
      >
        <RankDonuts runs={runs} />
      </ChartCard>

      <div className="grid gap-3 sm:grid-cols-2">
        <ChartCard
          title="elasticsearch took"
          unit="mean, server-reported"
          columns={["mode", "mean took"]}
          rows={table(took)}
          hint="The cluster's own time. The gap between this and p95 latency is transport, not retrieval."
        >
          <ModeBars data={took} />
        </ChartCard>

        <ChartCard
          title="throughput"
          unit="sequential, one client"
          columns={["mode", "throughput"]}
          rows={table(throughput)}
          hint="One query at a time, so this is a latency reciprocal — not a capacity figure for the cluster."
        >
          <ModeBars data={throughput} />
        </ChartCard>

        <ChartCard
          title="cost per 1k queries"
          unit="embedding, priced at the hosted rate"
          columns={["mode", "per 1k"]}
          rows={table(cost)}
          hint="Inference runs locally, so nothing was spent. This prices the same tokens at the hosted rate for comparison. BM25 embeds nothing, so it costs nothing."
        >
          <ModeBars data={cost} />
        </ChartCard>
      </div>

      {runs.map((run) =>
        run.probes.length > 0 ? (
          <ChartCard
            key={run.run_id}
            title={`probe by probe · ${MODES[run.mode].label}`}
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
        {runs.map((run) => MODES[run.mode].label).join(" · ")} measured back to back on the same
        probes,{" "}
        {runs[0].repeats > 0
          ? `${runs[0].repeats} repeats per probe with the median kept`
          : "replayed from the query log"}
        . {runs[0].ground_truth}.
      </p>
    </div>
  );
}

/** Probe counts per rank bucket, for the table twin. */
function bucketCounts(run: BenchmarkRun): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const probe of run.probes) {
    if (probe.expected_product_id === null || probe.error !== null) continue;
    const bucket = rankBucket(probe.found ? probe.rank : null);
    counts[bucket] = (counts[bucket] ?? 0) + 1;
  }
  return counts;
}
