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
import { batchFinishedAt } from "@/lib/batches";
import { formatMs, formatPercent, formatTimestamp } from "@/lib/format";
import { MODE_ORDER, MODES } from "@/lib/modes";
import type { BenchmarkRun } from "@/lib/types";

/** How each mode has moved across successive measurements.
 *
 *  A single run tells you what the cluster did once. This tells you whether that
 *  number holds — whether hybrid's p95 is genuinely 40ms or was 40ms on the run
 *  you happened to look at. A line that wanders by more than the gap between
 *  modes means the gap is not a finding yet.
 *
 *  Oldest on the left. Every batch plotted here shares a probe source and a k;
 *  the caller is responsible for that, because mixing probe sources on one
 *  quality axis compares two different difficulties.
 */
export default function RunTrend({
  batches,
  metric,
}: {
  /** Newest first, as the API returns them. */
  batches: BenchmarkRun[][];
  metric: "p95" | "recall";
}) {
  const modes = MODE_ORDER.filter((mode) =>
    batches.some((batch) => batch.some((run) => run.mode === mode))
  );

  const config: ChartConfig = Object.fromEntries(
    modes.map((mode) => [mode, { label: MODES[mode].label, color: MODES[mode].color }])
  );

  const format = (value: number | null) =>
    metric === "p95" ? formatMs(value) : formatPercent(value);

  const data = [...batches].reverse().map((batch) => {
    const row: Record<string, string | number | null> = {
      at: formatTimestamp(batchFinishedAt(batch)),
    };
    for (const mode of modes) {
      const run = batch.find((entry) => entry.mode === mode);
      row[mode] = value(run, metric);
    }
    return row;
  });

  return (
    <ChartContainer config={config} className="aspect-auto h-[240px] w-full">
      <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -8 }}>
        <CartesianGrid vertical={false} />
        <XAxis
          dataKey="at"
          axisLine={false}
          tickLine={false}
          tickMargin={8}
          interval="preserveStartEnd"
          tick={{ fontSize: 10, fontFamily: "var(--font-mono)" }}
        />
        <YAxis
          axisLine={false}
          tickLine={false}
          width={52}
          // Recall is a bounded fraction, so its axis is the bound; latency has
          // no ceiling and takes the data's.
          domain={metric === "recall" ? [0, 1] : [0, "auto"]}
          tickFormatter={(raw: number) => format(raw)}
          tick={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
        />
        <ChartTooltip
          cursor={{ stroke: "hsl(var(--chart-axis))", strokeWidth: 1 }}
          content={
            <ChartTooltipContent
              indicator="line"
              formatter={(raw) => format(typeof raw === "number" ? raw : null)}
            />
          }
        />
        <ChartLegend content={<ChartLegendContent />} />
        {modes.map((mode) => (
          <Line
            key={mode}
            dataKey={mode}
            type="monotone"
            stroke={MODES[mode].color}
            strokeWidth={2}
            strokeLinecap="round"
            strokeLinejoin="round"
            // A mode that was not in a given batch leaves a gap rather than a
            // line drawn through a value nobody measured.
            connectNulls={false}
            dot={{ r: 3, strokeWidth: 2, stroke: "hsl(var(--chart-surface))", fill: MODES[mode].color }}
            activeDot={{ r: 5, strokeWidth: 2, stroke: "hsl(var(--chart-surface))" }}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ChartContainer>
  );
}

function value(run: BenchmarkRun | undefined, metric: "p95" | "recall"): number | null {
  if (!run) return null;
  return metric === "p95" ? run.summary.latency_ms.p95 : run.summary.recall_at_k;
}

/** The table twin's rows, so the trend is readable without the plot. */
export function trendRows(
  batches: BenchmarkRun[][],
  metric: "p95" | "recall"
): { columns: string[]; rows: string[][] } {
  const modes = MODE_ORDER.filter((mode) =>
    batches.some((batch) => batch.some((run) => run.mode === mode))
  );
  const format = (raw: number | null) =>
    metric === "p95" ? formatMs(raw) : formatPercent(raw);

  return {
    columns: ["run", ...modes.map((mode) => MODES[mode].label)],
    rows: [...batches]
      .reverse()
      .map((batch) => [
        formatTimestamp(batchFinishedAt(batch)),
        ...modes.map((mode) => format(value(batch.find((run) => run.mode === mode), metric))),
      ]),
  };
}
