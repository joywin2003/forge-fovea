"use client";

import { useState } from "react";
import { formatMs, formatPercent } from "@/lib/format";
import { MODES } from "@/lib/modes";
import type { BenchmarkRun } from "@/lib/types";

/** What the three modes actually are, next to what they scored.
 *
 *  Every chart below this is a comparison, and a comparison of things the reader
 *  cannot name is just shapes. This is also where the colour mapping is learned
 *  once — the swatch beside each name is the same hue the mode wears in the
 *  latency curve, the donuts and the trade-off plot — so the charts do not each
 *  have to re-teach it.
 *
 *  The mechanism line is always visible; the trade-off paragraph is behind a
 *  toggle, because a reader who already knows what RRF is should not have to
 *  scroll past three paragraphs to reach the numbers.
 */
export default function ModeExplainer({ runs }: { runs: BenchmarkRun[] }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-2 sm:grid-cols-3">
        {runs.map((run) => {
          const meta = MODES[run.mode];
          return (
            <article key={run.run_id} className="card-surface flex flex-col gap-2 px-4 py-3">
              <header className="flex items-center gap-2">
                <span
                  aria-hidden
                  className="h-2.5 w-2.5 shrink-0 rounded-[2px]"
                  style={{ backgroundColor: meta.color }}
                />
                <h4 className="text-sm text-foreground">{meta.title}</h4>
              </header>

              <p className="text-xs leading-relaxed text-muted-foreground">{meta.mechanism}</p>

              {open && (
                <p className="border-t border-line pt-2 text-xs leading-relaxed text-muted-foreground">
                  {meta.tradeoff}
                </p>
              )}

              <dl className="mt-auto flex items-baseline gap-4 border-t border-line pt-2">
                <div>
                  <dt className="meta">recall@{run.k}</dt>
                  <dd className="mt-0.5 font-mono text-xs tabular-nums">
                    {formatPercent(run.summary.recall_at_k)}
                  </dd>
                </div>
                <div>
                  <dt className="meta">p95</dt>
                  <dd className="mt-0.5 font-mono text-xs tabular-nums">
                    {formatMs(run.summary.latency_ms.p95)}
                  </dd>
                </div>
              </dl>
            </article>
          );
        })}
      </div>

      <button
        type="button"
        onClick={() => setOpen((previous) => !previous)}
        aria-expanded={open}
        className="meta self-start text-muted-foreground transition-colors hover:text-foreground"
      >
        {open ? "hide" : "show"} what each one trades away
      </button>
    </div>
  );
}
