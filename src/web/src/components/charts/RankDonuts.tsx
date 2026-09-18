"use client";

import { Pie, PieChart } from "recharts";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { MODES, RANK_BUCKETS, rankBucket, type RankBucketKey } from "@/lib/modes";
import type { BenchmarkRun } from "@/lib/types";

/** Where each mode's answers landed, as part-to-whole.
 *
 *  This is the chart that turns "recall@10 = 66.7%" into something a reader can
 *  act on. Recall counts a product found at rank 1 and one scraping in at rank 9
 *  as the same event; a shopper does not. The four slices split the same probes
 *  into landed first, landed on the visible row, landed somewhere in the top k,
 *  and never came back — so two modes with identical recall can look completely
 *  different here, which is the point.
 *
 *  Small multiples rather than one donut with a mode switch: comparing three
 *  compositions is the job, and a control the reader has to operate to see the
 *  second one makes the comparison something they have to remember instead of
 *  something they can see.
 *
 *  The slice colours are one hue in monotone steps, not four identities: rank is
 *  an ordered scale, so the order belongs in the colour. The legend is shared by
 *  all three donuts — it is the same four buckets each time.
 */

type Slice = { key: RankBucketKey; label: string; value: number; fill: string };

export default function RankDonuts({ runs }: { runs: BenchmarkRun[] }) {
  const charts = runs
    .map((run) => ({ run, slices: slicesFor(run) }))
    .filter((entry) => entry.slices !== null) as { run: BenchmarkRun; slices: Slice[] }[];

  if (charts.length === 0) {
    return (
      <p className="meta py-10 text-center">
        no ground truth — where the product landed is unmeasurable for these probes
      </p>
    );
  }

  const config: ChartConfig = Object.fromEntries(
    RANK_BUCKETS.map((bucket) => [bucket.key, { label: bucket.label, color: bucket.color }])
  );

  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-2 sm:grid-cols-3">
        {charts.map(({ run, slices }) => {
          const scored = slices.reduce((total, slice) => total + slice.value, 0);
          const found = scored - (slices.find((slice) => slice.key === "missed")?.value ?? 0);
          return (
            <figure key={run.run_id} className="flex flex-col items-center">
              <div className="relative w-full">
                <ChartContainer config={config} className="aspect-square h-[132px] w-full">
                  <PieChart>
                    <ChartTooltip
                      content={
                        <ChartTooltipContent
                          hideLabel
                          formatter={(value) =>
                            `${value} of ${scored} ${scored === 1 ? "probe" : "probes"}`
                          }
                        />
                      }
                    />
                    <Pie
                      data={slices}
                      dataKey="value"
                      nameKey="key"
                      innerRadius="62%"
                      outerRadius="94%"
                      startAngle={90}
                      endAngle={-270}
                      // The 2px separation is the surface showing through, not a
                      // stroke drawn around each slice.
                      paddingAngle={2}
                      stroke="none"
                      isAnimationActive={false}
                    />
                  </PieChart>
                </ChartContainer>
                {/* The hole carries the headline for this mode, so the donut is
                    readable without counting slices. */}
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-sm text-foreground">
                    {found}/{scored}
                  </span>
                  <span className="meta">found</span>
                </div>
              </div>
              <figcaption className="mt-1 flex items-center gap-1.5">
                <span
                  aria-hidden
                  className="h-2 w-2 shrink-0 rounded-[2px]"
                  style={{ backgroundColor: MODES[run.mode].color }}
                />
                <span className="font-mono text-[11px] text-muted-foreground">
                  {MODES[run.mode].label}
                </span>
              </figcaption>
            </figure>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line pt-2">
        {RANK_BUCKETS.map((bucket) => (
          <span key={bucket.key} className="flex items-center gap-1.5">
            <span
              aria-hidden
              className="h-2 w-2 shrink-0 rounded-[2px]"
              style={{ backgroundColor: bucket.color }}
            />
            <span className="meta">{bucket.label}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

/** null when the run has no scorable probe: a custom probe set nobody supplied
 *  ground truth for has no rank to bucket, which is not four zeroes. */
function slicesFor(run: BenchmarkRun): Slice[] | null {
  const scored = run.probes.filter(
    (probe) => probe.expected_product_id !== null && probe.error === null
  );
  if (scored.length === 0) return null;

  const counts = new Map<RankBucketKey, number>();
  for (const probe of scored) {
    const bucket = rankBucket(probe.found ? probe.rank : null);
    counts.set(bucket, (counts.get(bucket) ?? 0) + 1);
  }

  // Empty buckets are dropped rather than drawn as zero-width slices, which
  // recharts renders as a hairline artefact at the padding angle.
  return RANK_BUCKETS.filter((bucket) => (counts.get(bucket.key) ?? 0) > 0).map((bucket) => ({
    key: bucket.key,
    label: bucket.label,
    value: counts.get(bucket.key) as number,
    fill: bucket.color,
  }));
}
