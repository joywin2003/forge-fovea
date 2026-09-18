"use client";

import { useState } from "react";
import { formatMs, formatPercent, formatRatio, formatTimestamp, formatUsd } from "@/lib/format";
import type { BenchmarkProbe, BenchmarkRun } from "@/lib/types";

/** One run: its headline metrics, and the products each probe actually
 *  returned. The per-probe list is what makes a recall number checkable — a
 *  figure with no way to see which query failed is not a measurement anyone can
 *  act on. */
export default function BenchmarkRunCard({
  run,
  defaultOpen = false,
}: {
  run: BenchmarkRun;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const { summary, cost } = run;

  return (
    <article className="card-surface px-4 py-4">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex items-baseline gap-3">
          <span className="font-mono text-xs text-accent">{run.mode}</span>
          <span className="meta">
            {run.probe_source} · k={run.k} · nc={run.num_candidates}
            {run.repeats > 0 && ` · ${run.repeats}x`}
          </span>
        </div>
        <span className="meta">{formatTimestamp(run.finished_at)}</span>
      </header>

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
        <Metric label={`recall@${run.k}`} value={formatPercent(summary.recall_at_k)} />
        <Metric label="mrr" value={formatRatio(summary.mrr)} />
        <Metric label="p50 latency" value={formatMs(summary.latency_ms.p50)} />
        <Metric label="p95 latency" value={formatMs(summary.latency_ms.p95)} />
        <Metric label="es took (mean)" value={formatMs(summary.es_took_ms.mean)} />
        <Metric label="throughput" value={`${summary.throughput_qps.toFixed(1)} q/s`} />
        <Metric label="cost / query" value={formatUsd(cost.priced_per_query_usd)} />
        <Metric label="cost / 1k queries" value={formatUsd(cost.priced_per_1k_queries_usd)} />
      </dl>

      <p className="meta mt-3">
        {summary.measured}/{summary.queries} measured
        {summary.failures > 0 && ` · ${summary.failures} failed`}
        {summary.scored_queries === 0 && " · no ground truth, recall unmeasurable"}
      </p>

      {run.probes.length > 0 && (
        <>
          <button
            type="button"
            onClick={() => setOpen((previous) => !previous)}
            className="meta mt-3 text-muted-foreground transition-colors hover:text-foreground"
            aria-expanded={open}
          >
            {open ? "hide" : "show"} {run.probes.length} probe
            {run.probes.length === 1 ? "" : "s"} and their results
          </button>
          {open && (
            <div className="mt-3 flex flex-col gap-3 border-t border-line pt-3">
              {run.probes.map((probe, index) => (
                <ProbeRow key={`${probe.query}-${index}`} probe={probe} />
              ))}
            </div>
          )}
        </>
      )}

      <p className="mt-3 border-t border-line pt-3 text-xs leading-relaxed text-muted-foreground">
        {run.ground_truth}. {cost.basis}.
      </p>
    </article>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="meta">{label}</dt>
      <dd className="mt-1 font-mono text-sm tabular-nums">{value}</dd>
    </div>
  );
}

function ProbeRow({ probe }: { probe: BenchmarkProbe }) {
  return (
    <div className="pl-1">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-sm">
          <span className="text-muted-foreground">“</span>
          {probe.query.length > 90 ? `${probe.query.slice(0, 90)}…` : probe.query}
          <span className="text-muted-foreground">”</span>
        </p>
        <p className="meta shrink-0">
          {probe.expected_product_id === null
            ? "no ground truth"
            : probe.found
              ? `found at rank ${probe.rank}`
              : `missed (not in top ${probe.hits.length})`}{" "}
          · {formatMs(probe.latency_ms)}
        </p>
      </div>

      {probe.error ? (
        <p className="mt-1 text-xs text-muted-foreground">failed: {probe.error}</p>
      ) : (
        <ol className="mt-1.5 flex flex-col gap-0.5">
          {probe.hits.slice(0, 5).map((hit) => (
            <li
              key={`${hit.rank}-${hit.product_id}`}
              className={`flex items-baseline gap-2 text-xs ${
                hit.is_expected ? "text-accent" : "text-muted-foreground"
              }`}
            >
              <span className="font-mono tabular-nums text-faint">
                {String(hit.rank).padStart(2, "0")}
              </span>
              <span className="flex-1 truncate">
                {hit.title || <span className="text-faint">(title unavailable)</span>}
              </span>
              <span className="font-mono tabular-nums text-faint">{hit.product_id}</span>
              {hit.is_expected && <span aria-label="expected product">◆</span>}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
