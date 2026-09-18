"use client";

import type { BenchmarkProbe } from "@/lib/types";

/** Where each probe's known product actually landed.
 *
 *  This is the chart that makes recall checkable. "recall@10 = 0.667" says four
 *  of six were found; this says *which* four, and how near the top — a product
 *  found at rank 1 and one scraping in at rank 9 are the same number to recall
 *  and very different to a shopper. Misses are shown in place rather than
 *  dropped, so a bad probe is visible instead of silently absent.
 *
 *  One filled cell per row on an ordinal 1..k scale: position carries the value,
 *  so nothing here depends on colour.
 */
export default function RankStrip({ probes, k }: { probes: BenchmarkProbe[]; k: number }) {
  const scored = probes.filter((probe) => probe.expected_product_id !== null);

  if (scored.length === 0) {
    return (
      <p className="meta py-6 text-center">
        no ground truth — rank is unmeasurable for these probes
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      {scored.map((probe, index) => (
        <div key={`${probe.query}-${index}`} className="flex items-center gap-3">
          <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">
            {probe.query}
          </span>
          <div
            className="flex shrink-0 items-center gap-[2px]"
            role="img"
            aria-label={
              probe.found
                ? `${probe.query}: expected product at rank ${probe.rank} of ${k}`
                : `${probe.query}: expected product not in top ${k}`
            }
            title={
              probe.found ? `found at rank ${probe.rank} of ${k}` : `missed — not in the top ${k}`
            }
          >
            {Array.from({ length: k }).map((_, slot) => {
              const hit = probe.rank === slot + 1;
              return (
                <span
                  key={slot}
                  className={`h-2.5 w-2.5 rounded-[2px] ${hit ? "bg-foreground" : "bg-line"}`}
                />
              );
            })}
            {/* The miss marker sits past rank k, where a miss actually is. */}
            <span
              className={`ml-1.5 w-4 text-center font-mono text-[11px] tabular-nums ${
                probe.found ? "text-faint" : "text-foreground"
              }`}
            >
              {probe.found ? probe.rank : "×"}
            </span>
          </div>
        </div>
      ))}

      <div className="flex items-center justify-between border-t border-line pt-2">
        <span className="meta">rank 1 → {k}</span>
        <span className="meta">
          {scored.filter((probe) => probe.found).length}/{scored.length} found
        </span>
      </div>
    </div>
  );
}
