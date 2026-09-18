"use client";

import { CartesianGrid, Line, LineChart, XAxis, YAxis } from "recharts";
import {
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart";
import { formatMs } from "@/lib/format";
import { MODES } from "@/lib/modes";
import type { BenchmarkRun } from "@/lib/types";

/** The latency distribution of each mode as a curve across its percentiles.
 *
 *  A mean hides the shape that matters. Two modes can share a mean and have
 *  very different tails, and the tail is what a user feels — so the x-axis is
 *  the percentile itself and the line's rise from p50 to p99 *is* the tail. A
 *  flat line is a mode that behaves the same for everybody; a line that kicks up
 *  at the right is one that is occasionally slow.
 *
 *  One axis, one unit: every series is milliseconds against the same cluster, so
 *  the shared scale is the comparison rather than a distortion.
 *
 *  Identity rests on the legend and the tooltip rather than end labels. These
 *  lines converge at the left and can sit within a millisecond of each other at
 *  p50, where three labels would detach from their lines and read as noise.
 */

const STOPS = ["p50", "p90", "p95", "p99", "max"] as const;

export default function LatencyCurve({ runs }: { runs: BenchmarkRun[] }) {
  const config: ChartConfig = Object.fromEntries(
    runs.map((run) => [run.mode, { label: MODES[run.mode].label, color: MODES[run.mode].color }])
  );

  const data = STOPS.map((stop) => {
    const row: Record<string, string | number> = { stop };
    for (const run of runs) row[run.mode] = run.summary.latency_ms[stop];
    return row;
  });

  return (
    <ChartContainer config={config} className="aspect-auto h-[240px] w-full">
      <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -8 }}>
        {/* Horizontal hairlines only: the x positions are five named stops, not
            a continuous scale, so vertical rules would imply a spacing the
            percentiles do not have. */}
        <CartesianGrid vertical={false} />
        <XAxis
          dataKey="stop"
          axisLine={false}
          tickLine={false}
          tickMargin={8}
          tick={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
        />
        <YAxis
          axisLine={false}
          tickLine={false}
          width={52}
          tickFormatter={(value: number) => formatMs(value)}
          tick={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
        />
        <ChartTooltip
          cursor={{ stroke: "hsl(var(--chart-axis))", strokeWidth: 1 }}
          content={
            <ChartTooltipContent
              indicator="line"
              formatter={(value) => formatMs(typeof value === "number" ? value : null)}
            />
          }
        />
        <ChartLegend content={<ChartLegendContent />} />
        {runs.map((run) => (
          <Line
            key={run.run_id}
            dataKey={run.mode}
            type="monotone"
            stroke={MODES[run.mode].color}
            strokeWidth={2}
            strokeLinecap="round"
            strokeLinejoin="round"
            // 8px markers with a 2px surface ring, so a point stays legible
            // where two modes cross.
            dot={{ r: 3, strokeWidth: 2, stroke: "hsl(var(--chart-surface))", fill: MODES[run.mode].color }}
            activeDot={{ r: 5, strokeWidth: 2, stroke: "hsl(var(--chart-surface))" }}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ChartContainer>
  );
}
