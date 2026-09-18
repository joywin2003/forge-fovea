"use client";

/** Horizontal bars, one row per retrieval mode, one metric per chart.
 *
 *  Small multiples rather than a grouped chart: recall is a fraction, latency is
 *  milliseconds and cost is dollars, and putting two of those on one plot needs
 *  a second y-axis — the single most misleading thing a chart can do. Each
 *  metric gets its own card and its own scale.
 *
 *  One series per chart, so there is no legend and no categorical palette: the
 *  row label carries identity, and every bar is the same ink. Colouring bars
 *  darker-where-bigger would double-encode the length the bar already shows.
 */
export type BarDatum = {
  label: string;
  value: number;
  /** Pre-formatted for display; the raw value only drives the geometry. */
  display: string;
  /** Extra context for the hover tooltip. */
  detail?: string;
};

export default function MetricBars({
  data,
  max,
  emptyLabel = "not measured",
}: {
  data: BarDatum[];
  /** Shared ceiling for the scale. Defaults to the largest value present. */
  max?: number;
  emptyLabel?: string;
}) {
  const measured = data.filter((datum) => Number.isFinite(datum.value));
  // A zero or absent ceiling would divide by zero; a flat-zero series renders as
  // empty tracks, which is the honest picture.
  const ceiling = Math.max(max ?? 0, ...measured.map((datum) => datum.value), 0);

  if (measured.length === 0) {
    return <p className="meta py-6 text-center">{emptyLabel}</p>;
  }

  return (
    <ul className="flex flex-col gap-3">
      {data.map((datum) => {
        const missing = !Number.isFinite(datum.value);
        const fraction = ceiling > 0 && !missing ? datum.value / ceiling : 0;
        return (
          <li key={datum.label} className="group">
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-mono text-[11px] text-muted-foreground">{datum.label}</span>
              {/* Direct label on every row is acceptable here because a row IS
                  the data point — there are three, not thirty. */}
              <span className="font-mono text-xs tabular-nums">
                {missing ? "—" : datum.display}
              </span>
            </div>
            <div
              className="mt-1.5 h-2 w-full rounded-sm bg-line"
              role="img"
              aria-label={`${datum.label}: ${missing ? emptyLabel : datum.display}`}
              title={datum.detail ?? `${datum.label} · ${missing ? emptyLabel : datum.display}`}
            >
              {/* Square at the baseline, 4px rounded at the data end. */}
              <div
                className="h-2 rounded-r-[4px] bg-foreground/85 transition-[width] duration-500 ease-out group-hover:bg-foreground"
                style={{ width: `${Math.max(fraction * 100, missing ? 0 : 1.5)}%` }}
              />
            </div>
          </li>
        );
      })}
    </ul>
  );
}
