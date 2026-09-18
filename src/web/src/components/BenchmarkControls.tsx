"use client";

import { useState } from "react";
import type { ProbeSource, RetrievalMode } from "@/lib/types";

export type RunConfig = {
  probe_source: ProbeSource;
  probe_count: number;
  modes: RetrievalMode[];
  k: number;
  num_candidates: number;
  repeats: number;
  warmup: number;
};

export const DEFAULT_CONFIG: RunConfig = {
  // The six generated shopper queries: small enough to finish while you watch,
  // and the only probe set whose recall number means anything.
  probe_source: "generated",
  probe_count: 6,
  modes: ["hybrid", "knn", "bm25"],
  k: 10,
  num_candidates: 200,
  repeats: 3,
  warmup: 1,
};

const SOURCES: { value: ProbeSource; label: string; hint: string }[] = [
  {
    value: "generated",
    label: "generated (6)",
    hint: "Shopper queries written by Claude for a known product. Hard, and the only recall number worth quoting.",
  },
  {
    value: "esci",
    label: "esci (100)",
    hint: "Each probe is the product's own catalog text, so recall saturates near 1.0. Good for latency, weak for quality.",
  },
];

const MODES: RetrievalMode[] = ["hybrid", "knn", "bm25"];

export default function BenchmarkControls({
  running,
  onRun,
}: {
  running: boolean;
  onRun: (config: RunConfig) => void;
}) {
  const [config, setConfig] = useState<RunConfig>(DEFAULT_CONFIG);
  const source = SOURCES.find((entry) => entry.value === config.probe_source);
  const maximum = config.probe_source === "esci" ? 100 : 6;
  const searches = Math.min(config.probe_count, maximum) * config.repeats * config.modes.length;

  function toggleMode(mode: RetrievalMode) {
    setConfig((previous) => {
      const next = previous.modes.includes(mode)
        ? previous.modes.filter((entry) => entry !== mode)
        : [...previous.modes, mode];
      // At least one mode, or there is nothing to measure.
      return { ...previous, modes: next.length ? next : previous.modes };
    });
  }

  return (
    <div className="card-surface flex flex-col gap-4 px-4 py-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="meta w-20">probes</span>
        {SOURCES.map((entry) => (
          <button
            key={entry.value}
            type="button"
            onClick={() =>
              setConfig((previous) => ({
                ...previous,
                probe_source: entry.value,
                probe_count: entry.value === "esci" ? 100 : 6,
              }))
            }
            className={`card-lift px-3 py-1.5 text-xs ${
              config.probe_source === entry.value
                ? "text-foreground"
                : "text-muted-foreground hover:text-foreground"
            }`}
            aria-pressed={config.probe_source === entry.value}
          >
            {entry.label}
          </button>
        ))}
      </div>

      {source && <p className="text-xs leading-relaxed text-muted-foreground">{source.hint}</p>}

      <div className="flex flex-wrap items-center gap-2">
        <span className="meta w-20">modes</span>
        {MODES.map((mode) => (
          <button
            key={mode}
            type="button"
            onClick={() => toggleMode(mode)}
            className={`card-lift px-3 py-1.5 font-mono text-xs ${
              config.modes.includes(mode)
                ? "text-accent"
                : "text-muted-foreground hover:text-foreground"
            }`}
            aria-pressed={config.modes.includes(mode)}
          >
            {mode}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-4">
        <NumberField
          label="k"
          value={config.k}
          min={1}
          max={100}
          onChange={(k) => setConfig((previous) => ({ ...previous, k }))}
        />
        <NumberField
          label="candidates"
          value={config.num_candidates}
          min={1}
          max={10000}
          onChange={(num_candidates) => setConfig((previous) => ({ ...previous, num_candidates }))}
        />
        <NumberField
          label="repeats"
          value={config.repeats}
          min={1}
          max={50}
          onChange={(repeats) => setConfig((previous) => ({ ...previous, repeats }))}
        />
        <NumberField
          label="warmup"
          value={config.warmup}
          min={0}
          max={20}
          onChange={(warmup) => setConfig((previous) => ({ ...previous, warmup }))}
        />
      </div>

      <div className="flex items-center justify-between gap-4 border-t border-line pt-3">
        <p className="meta">
          {searches.toLocaleString()} searches
          {config.warmup > 0 &&
            ` + ${(config.warmup * config.modes.length).toLocaleString()} warmup`}
        </p>
        <button
          type="button"
          disabled={running}
          onClick={() => onRun({ ...config, probe_count: Math.min(config.probe_count, maximum) })}
          className="rounded-md bg-accent px-4 py-2 text-xs text-accent-foreground transition-opacity duration-200 disabled:opacity-30"
        >
          {running ? "measuring…" : "run benchmark"}
        </button>
      </div>
    </div>
  );
}

function NumberField({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (value: number) => void;
}) {
  return (
    <label className="flex items-center gap-2">
      <span className="meta">{label}</span>
      <input
        type="number"
        value={value}
        min={min}
        max={max}
        onChange={(event) => {
          const next = Number(event.target.value);
          // Clamped here rather than trusting the input: the API rejects
          // out-of-range values with a 422 that reads like a bug to a user.
          if (Number.isFinite(next)) onChange(Math.min(Math.max(next, min), max));
        }}
        className="w-20 rounded-md border border-line bg-transparent px-2 py-1 font-mono text-xs tabular-nums focus:border-accent focus:outline-none"
      />
    </label>
  );
}
