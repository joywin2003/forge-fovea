"use client";

import { formatMs } from "@/lib/format";
import type { LatencyPercentiles } from "@/lib/types";

/** The latency distribution per mode, as a range from min to max with markers
 *  at p50 and p95.
 *
 *  A mean alone hides the shape that matters: two modes with the same mean can
 *  have very different tails, and the tail is what a user actually feels. The
 *  rows share one x-scale — they are all milliseconds against the same cluster,
 *  so a shared scale is the comparison, not a distortion.
 *
 *  Only p50 and p95 are labelled. Labelling all six percentiles would be a
 *  number on every point; the rest are in the tooltip and the table view.
 */
export default function LatencyStrip({
  rows,
}: {
  rows: { label: string; percentiles: LatencyPercentiles }[];
}) {
  const ceiling = Math.max(...rows.map((row) => row.percentiles.max), 1);

  return (
    <div className="flex flex-col gap-4">
      {rows.map(({ label, percentiles }) => {
        const position = (value: number) => `${(value / ceiling) * 100}%`;
        const width = `${((percentiles.max - percentiles.min) / ceiling) * 100}%`;
        return (
          <div key={label}>
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-mono text-[11px] text-muted-foreground">{label}</span>
              <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                p50 {formatMs(percentiles.p50)} · p95 {formatMs(percentiles.p95)}
              </span>
            </div>

            <div
              className="relative mt-2 h-4"
              title={`${label} · min ${formatMs(percentiles.min)} · p50 ${formatMs(
                percentiles.p50
              )} · p90 ${formatMs(percentiles.p90)} · p95 ${formatMs(
                percentiles.p95
              )} · p99 ${formatMs(percentiles.p99)} · max ${formatMs(percentiles.max)}`}
            >
              {/* The full track, recessive: it is the scale, not data. */}
              <div className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-line" />
              {/* min..max span. 2px tall keeps it a line, not a block. */}
              <div
                className="absolute top-1/2 h-0.5 -translate-y-1/2 rounded-full bg-foreground/30"
                style={{ left: position(percentiles.min), width }}
              />
              {/* p50 and p95 markers, each with a 2px surface ring so they stay
                  legible where they overlap on a tight distribution. */}
              <Marker at={position(percentiles.p50)} filled label="p50" />
              <Marker at={position(percentiles.p95)} label="p95" />
            </div>
          </div>
        );
      })}

      <div className="flex items-center gap-4 border-t border-line pt-2">
        <LegendKey filled label="p50" />
        <LegendKey label="p95" />
        <span className="meta ml-auto">0 – {formatMs(ceiling)}</span>
      </div>
    </div>
  );
}

function Marker({ at, filled, label }: { at: string; filled?: boolean; label: string }) {
  return (
    <span
      aria-label={label}
      className={`absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-card ${
        filled ? "bg-foreground" : "border-2 border-foreground bg-card"
      }`}
      style={{ left: at }}
    />
  );
}

/** Two markers on one plot is two series, so a legend is present rather than
 *  relying on the reader matching shapes. */
function LegendKey({ filled, label }: { filled?: boolean; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span
        className={`h-2.5 w-2.5 rounded-full ${
          filled ? "bg-foreground" : "border-2 border-foreground"
        }`}
      />
      <span className="meta">{label}</span>
    </span>
  );
}
