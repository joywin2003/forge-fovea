"use client";

import * as React from "react";
import * as Recharts from "recharts";
import { cn } from "@/lib/utils";

/** The shadcn/ui chart primitive, trimmed to what this app uses and typed
 *  against recharts 3.
 *
 *  Three things it provides that hand-rolling every chart would not:
 *  a `ChartConfig` that maps a series key to its label and colour in one place
 *  (so a mode's colour follows the mode, never its column position), a
 *  responsive container that injects those colours as scoped CSS variables, and
 *  one tooltip and one legend shared by every chart on the page.
 *
 *  It is deliberately not the full upstream file: the `theme` variant of a
 *  config item is dropped, because this app has a single dark surface and a
 *  light/dark pair would be two palettes to validate instead of one.
 */

export type ChartConfig = Record<
  string,
  {
    label?: React.ReactNode;
    /** Any CSS colour. Exposed to children as `var(--color-<key>)`. */
    color?: string;
  }
>;

type ChartContextValue = { config: ChartConfig };

const ChartContext = React.createContext<ChartContextValue | null>(null);

function useChart() {
  const context = React.useContext(ChartContext);
  if (!context) throw new Error("useChart must be used inside a <ChartContainer>");
  return context;
}

/** Wraps a recharts tree in a responsive box and publishes the config's colours
 *  as CSS variables on that box, so a series can be referenced as
 *  `var(--color-hybrid)` from anywhere inside — including the tooltip and legend,
 *  which are rendered outside the chart's own data scope. */
export function ChartContainer({
  id,
  className,
  children,
  config,
  ...props
}: React.ComponentProps<"div"> & {
  config: ChartConfig;
  children: React.ComponentProps<typeof Recharts.ResponsiveContainer>["children"];
}) {
  const uniqueId = React.useId();
  const chartId = `chart-${id ?? uniqueId.replace(/:/g, "")}`;

  return (
    <ChartContext.Provider value={{ config }}>
      <div
        data-chart={chartId}
        className={cn(
          "flex aspect-video justify-center text-xs",
          // Recharts draws its chrome as SVG elements with their own defaults;
          // these pull axes, grid and focus rings onto the app's own tokens.
          "[&_.recharts-cartesian-axis-tick_text]:fill-faint",
          "[&_.recharts-cartesian-grid_line]:stroke-chart-grid",
          "[&_.recharts-cartesian-axis-line]:stroke-chart-axis",
          "[&_.recharts-cartesian-axis-tick-line]:stroke-transparent",
          "[&_.recharts-polar-grid_[stroke='#ccc']]:stroke-chart-grid",
          "[&_.recharts-radial-bar-background-sector]:fill-muted",
          "[&_.recharts-reference-line_[stroke='#ccc']]:stroke-chart-axis",
          "[&_.recharts-sector]:outline-none",
          "[&_.recharts-surface]:outline-none",
          className
        )}
        {...props}
      >
        <ChartStyle id={chartId} config={config} />
        <Recharts.ResponsiveContainer>{children}</Recharts.ResponsiveContainer>
      </div>
    </ChartContext.Provider>
  );
}

/** The config's colours, emitted as a scoped custom-property block. Scoped to
 *  the container's `data-chart` id so two charts on one page cannot overwrite
 *  each other's series colours. */
function ChartStyle({ id, config }: { id: string; config: ChartConfig }) {
  const colored = Object.entries(config).filter(([, item]) => item.color);
  if (colored.length === 0) return null;

  return (
    <style
      dangerouslySetInnerHTML={{
        __html: `[data-chart=${id}] {\n${colored
          .map(([key, item]) => `  --color-${key}: ${item.color};`)
          .join("\n")}\n}`,
      }}
    />
  );
}

export const ChartTooltip = Recharts.Tooltip;
export const ChartLegend = Recharts.Legend;

/** What recharts hands a custom tooltip or legend renderer. Declared locally
 *  rather than imported: recharts does not export these payload shapes as
 *  public types, and pinning to an internal one breaks on a minor upgrade. */
type PayloadEntry = {
  dataKey?: string | number;
  name?: string | number;
  value?: number | string;
  color?: string;
  payload?: Record<string, unknown> & { fill?: string };
};

/** The one tooltip every chart on the page uses.
 *
 *  A tooltip enhances and never gates: every value it shows is also reachable
 *  from a direct label or the table twin in `ChartCard`, so a reader who cannot
 *  hover loses nothing.
 */
export function ChartTooltipContent({
  active,
  payload,
  label,
  labelFormatter,
  formatter,
  hideLabel = false,
  hideIndicator = false,
  indicator = "dot",
  className,
}: {
  active?: boolean;
  payload?: PayloadEntry[];
  label?: React.ReactNode;
  labelFormatter?: (label: React.ReactNode, payload: PayloadEntry[]) => React.ReactNode;
  /** Returns the value cell. Charts pass their own unit formatter here. */
  formatter?: (value: number | string | undefined, entry: PayloadEntry) => React.ReactNode;
  hideLabel?: boolean;
  hideIndicator?: boolean;
  indicator?: "dot" | "line";
  className?: string;
}) {
  const { config } = useChart();

  if (!active || !payload?.length) return null;

  const heading = labelFormatter ? labelFormatter(label, payload) : label;

  return (
    <div
      className={cn(
        "grid min-w-[9rem] gap-1.5 rounded-md border border-white/15 bg-background/95 px-2.5 py-2 text-xs shadow-xl backdrop-blur-sm",
        className
      )}
    >
      {!hideLabel && heading !== undefined && heading !== null && (
        <p className="meta text-muted-foreground">{heading}</p>
      )}
      <div className="grid gap-1">
        {payload.map((entry, index) => {
          const key = String(entry.dataKey ?? entry.name ?? index);
          const item = config[key];
          const color = entry.color ?? entry.payload?.fill;
          return (
            <div key={key} className="flex items-center gap-2">
              {!hideIndicator && color && (
                <span
                  aria-hidden
                  className={cn("shrink-0 rounded-[2px]", indicator === "dot" ? "h-2 w-2" : "h-0.5 w-3")}
                  style={{ backgroundColor: color }}
                />
              )}
              {/* Text wears text tokens; the swatch beside it carries identity. */}
              <span className="flex-1 text-muted-foreground">{item?.label ?? key}</span>
              <span className="font-mono tabular-nums text-foreground">
                {formatter ? formatter(entry.value, entry) : entry.value}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** The legend. Always rendered when a chart carries two or more series, so
 *  identity never rests on colour-matching alone. */
export function ChartLegendContent({
  payload,
  className,
  verticalAlign = "bottom",
}: {
  payload?: PayloadEntry[];
  className?: string;
  verticalAlign?: "top" | "middle" | "bottom";
}) {
  const { config } = useChart();
  if (!payload?.length) return null;

  return (
    <div
      className={cn(
        "flex flex-wrap items-center justify-center gap-x-4 gap-y-1.5",
        verticalAlign === "top" ? "pb-3" : "pt-3",
        className
      )}
    >
      {payload.map((entry, index) => {
        const key = String(entry.dataKey ?? entry.name ?? index);
        const item = config[key];
        return (
          <span key={key} className="flex items-center gap-1.5">
            <span
              aria-hidden
              className="h-2 w-2 shrink-0 rounded-[2px]"
              style={{ backgroundColor: entry.color ?? entry.payload?.fill }}
            />
            <span className="meta text-muted-foreground">{item?.label ?? key}</span>
          </span>
        );
      })}
    </div>
  );
}
