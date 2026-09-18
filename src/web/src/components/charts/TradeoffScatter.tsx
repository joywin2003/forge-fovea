"use client";

import { CartesianGrid, LabelList, Scatter, ScatterChart, XAxis, YAxis, ZAxis } from "recharts";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { formatMs, formatPercent } from "@/lib/format";
import { MODES } from "@/lib/modes";
import type { BenchmarkRun, RetrievalMode } from "@/lib/types";

/** The decision chart: what each mode finds, against what it costs in time.
 *
 *  Every other chart on this page answers one question about one metric. This one
 *  answers the question the page exists for — which mode to ship — by putting
 *  quality on one axis and the tail latency on the other. Up is better, left is
 *  faster, so the top-left point is the mode with nothing to apologise for, and a
 *  point at the top-right is a mode whose accuracy is being paid for in
 *  milliseconds.
 *
 *  Three points is also the cap for this chart form. A scatter is an all-pairs
 *  plot — any two marks can sit side by side — and only the first three slots of
 *  the palette clear the colourblind floor pairwise, so the points are direct-
 *  labelled rather than left to hue.
 */

type Point = { mode: RetrievalMode; latency: number; recall: number; label: string };

export default function TradeoffScatter({ runs }: { runs: BenchmarkRun[] }) {
  const points: Point[] = runs
    .filter((run) => run.summary.recall_at_k !== null)
    .map((run) => ({
      mode: run.mode,
      latency: run.summary.latency_ms.p95,
      recall: run.summary.recall_at_k as number,
      label: MODES[run.mode].label,
    }));

  if (points.length === 0) {
    return (
      <p className="meta py-10 text-center">
        no ground truth — there is no quality axis to plot against latency
      </p>
    );
  }

  const config: ChartConfig = Object.fromEntries(
    points.map((point) => [point.mode, { label: point.label, color: MODES[point.mode].color }])
  );

  // Recall is a bounded fraction, so the axis is the bound. Scaling it to the
  // values present would turn a 4-point spread into the full height.
  const latencyCeiling = Math.max(...points.map((point) => point.latency)) * 1.25;

  return (
    <ChartContainer config={config} className="aspect-auto h-[260px] w-full">
      <ScatterChart margin={{ top: 16, right: 24, bottom: 16, left: -8 }}>
        <CartesianGrid />
        <XAxis
          type="number"
          dataKey="latency"
          name="p95 latency"
          domain={[0, latencyCeiling]}
          axisLine={false}
          tickLine={false}
          tickMargin={8}
          tickFormatter={(value: number) => formatMs(value)}
          tick={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
          label={{
            value: "p95 latency →",
            position: "insideBottomRight",
            offset: -8,
            style: { fontSize: 10, fill: "hsl(var(--faint))" },
          }}
        />
        <YAxis
          type="number"
          dataKey="recall"
          name="recall"
          domain={[0, 1]}
          axisLine={false}
          tickLine={false}
          width={52}
          tickFormatter={(value: number) => formatPercent(value)}
          tick={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
        />
        {/* Fixed mark size: the third channel carries nothing here, and letting
            recharts scale it would encode a value that does not exist. */}
        <ZAxis range={[90, 90]} />
        <ChartTooltip
          cursor={false}
          content={
            <ChartTooltipContent
              hideLabel
              formatter={(_value, entry) => {
                const point = entry.payload as Point | undefined;
                if (!point) return "—";
                return `${formatPercent(point.recall)} · ${formatMs(point.latency)}`;
              }}
            />
          }
        />
        {points.map((point) => (
          <Scatter
            key={point.mode}
            name={point.mode}
            dataKey="recall"
            data={[point]}
            fill={MODES[point.mode].color}
            // 2px surface ring, so two modes that land on the same spot stay
            // countable instead of merging into one blob.
            stroke="hsl(var(--chart-surface))"
            strokeWidth={2}
            isAnimationActive={false}
          >
            <LabelList
              dataKey="label"
              position="top"
              offset={10}
              className="fill-muted-foreground"
              style={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
            />
          </Scatter>
        ))}
      </ScatterChart>
    </ChartContainer>
  );
}
