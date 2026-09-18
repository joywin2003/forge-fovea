"use client";

import { Bar, BarChart, Cell, LabelList, XAxis, YAxis } from "recharts";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { MODES } from "@/lib/modes";
import type { RetrievalMode } from "@/lib/types";

export type ModeDatum = {
  mode: RetrievalMode;
  /** null when the metric is unmeasurable for this run — a probe set with no
   *  ground truth has no recall, and that is not zero. */
  value: number | null;
  /** Pre-formatted with its unit; the raw value only drives the geometry. */
  display: string;
};

/** One metric, one bar per retrieval mode.
 *
 *  Small multiples rather than one grouped chart: recall is a bounded fraction,
 *  latency is milliseconds and cost is dollars. Putting two of those on one plot
 *  needs a second y-axis, which is the single most misleading thing a chart can
 *  do — so each metric gets its own card and its own scale.
 *
 *  The bars are coloured per mode even though there is only one series here.
 *  That is not decoration: the same three colours identify the same three modes
 *  in the latency curve, the donuts and the trade-off plot, so a reader who has
 *  learned them once reads every chart on the page without consulting a legend.
 */
export default function ModeBars({
  data,
  /** Shared ceiling. Bounded metrics pass 1 so 0.667 does not render full. */
  max,
  emptyLabel = "not measured",
}: {
  data: ModeDatum[];
  max?: number;
  emptyLabel?: string;
}) {
  const measured = data.filter((datum) => datum.value !== null);
  if (measured.length === 0) {
    return <p className="meta py-10 text-center">{emptyLabel}</p>;
  }

  const ceiling = Math.max(max ?? 0, ...measured.map((datum) => datum.value as number));
  const config: ChartConfig = Object.fromEntries(
    data.map((datum) => [datum.mode, { label: MODES[datum.mode].label, color: MODES[datum.mode].color }])
  );

  return (
    <ChartContainer
      config={config}
      // Height grows with the row count instead of being fixed, so the labels
      // are never cropped by a container sized for a different number of modes.
      className="aspect-auto w-full"
      style={{ height: `${data.length * 42 + 8}px` }}
    >
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 56, bottom: 4, left: 0 }}>
        {/* No grid: with three labelled rows on a shared scale, gridlines would
            be chrome carrying nothing. Direct labels before gridlines. */}
        <XAxis type="number" domain={[0, ceiling === 0 ? 1 : ceiling]} hide />
        <YAxis
          type="category"
          dataKey="mode"
          width={78}
          axisLine={false}
          tickLine={false}
          tickFormatter={(mode: RetrievalMode) => MODES[mode].label}
          tick={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
        />
        <ChartTooltip
          cursor={{ fill: "hsl(var(--muted))", fillOpacity: 0.4 }}
          content={
            <ChartTooltipContent
              hideLabel
              formatter={(_value, entry) =>
                (entry.payload as ModeDatum | undefined)?.display ?? emptyLabel
              }
            />
          }
        />
        <Bar dataKey="value" barSize={14} radius={[0, 4, 4, 0]} isAnimationActive={false}>
          {data.map((datum) => (
            <Cell key={datum.mode} fill={MODES[datum.mode].color} />
          ))}
          {/* The value at the tip, on every row — legal here because a row *is*
              a data point and there are three of them, not thirty. */}
          <LabelList
            dataKey="display"
            position="right"
            offset={8}
            className="fill-foreground"
            style={{ fontSize: 11, fontFamily: "var(--font-mono)", fontVariantNumeric: "tabular-nums" }}
          />
        </Bar>
      </BarChart>
    </ChartContainer>
  );
}
