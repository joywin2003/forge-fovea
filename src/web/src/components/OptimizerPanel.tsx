"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useRole } from "@/lib/role";
import type { OptimizeResult, OptimizerHealth, OptimizerProfile } from "@/lib/types";

// Small enough to finish while someone watches a demo. The API's own defaults
// (8 probes, 12 design points, 3 rounds, 28 measurements) are tuned for a good
// answer rather than a short wait and can run for many minutes.
const DEFAULTS = {
  k: 10,
  probe_queries: 4,
  design_points: 6,
  rounds: 1,
  max_measurements: 10,
  target_recall: null as number | null,
  latency_budget_ms: null as number | null,
  generate_queries: false,
};

// The token is kept in sessionStorage rather than localStorage or a
// NEXT_PUBLIC_* variable: it should not be baked into the bundle where every
// visitor can read it, and it should not outlive the tab.
const TOKEN_KEY = "fovea.tuner-token";

export default function OptimizerPanel({ index }: { index: string }) {
  const { role } = useRole();
  const [token, setToken] = useState("");
  const [health, setHealth] = useState<OptimizerHealth | null>(null);
  const [profile, setProfile] = useState<OptimizerProfile | null>(null);
  const [config, setConfig] = useState(DEFAULTS);
  const [result, setResult] = useState<OptimizeResult | null>(null);
  const [running, setRunning] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    setToken(sessionStorage.getItem(TOKEN_KEY) ?? "");
  }, []);

  const saveToken = useCallback((next: string) => {
    setToken(next);
    sessionStorage.setItem(TOKEN_KEY, next);
  }, []);

  const check = useCallback(async () => {
    setError(null);
    try {
      setHealth(await api.optimizerHealth(role, token));
    } catch (caught) {
      setHealth(null);
      setError(describe(caught));
    }
  }, [role, token]);

  const loadProfile = useCallback(async () => {
    setError(null);
    try {
      setProfile(await api.optimizerProfile(role, token, index));
    } catch (caught) {
      setProfile(null);
      setError(describe(caught));
    }
  }, [role, token, index]);

  // A run is minutes long with no progress endpoint to poll, so the elapsed
  // counter is the only signal that anything is still happening.
  useEffect(() => {
    if (!running) return;
    const started = Date.now();
    const timer = setInterval(() => setElapsed(Math.round((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [running]);

  async function run() {
    setRunning(true);
    setError(null);
    setNotice(null);
    setResult(null);
    setElapsed(0);
    abort.current = new AbortController();
    try {
      // An unset bound is omitted rather than sent as null. Both are accepted
      // by the request model, but omitting keeps the server-side log of
      // non-default fields readable.
      const { target_recall, latency_budget_ms, ...rest } = config;
      const body = {
        ...rest,
        ...(target_recall === null ? {} : { target_recall }),
        ...(latency_budget_ms === null ? {} : { latency_budget_ms }),
      };
      setResult(await api.runOptimize(role, token, index, body, abort.current.signal));
      void check();
    } catch (caught) {
      if ((caught as Error)?.name === "AbortError") {
        // The run keeps going server-side; only the browser stopped waiting.
        setNotice("Stopped watching. The run continues on the server — re-check status below.");
      } else {
        setError(describe(caught));
      }
    } finally {
      setRunning(false);
      abort.current = null;
    }
  }

  async function forget() {
    setError(null);
    setNotice(null);
    try {
      const removed = await api.forgetMeasurements(role, token, index);
      setNotice(`Discarded ${removed.removed} stored measurement rows for ${removed.index}.`);
    } catch (caught) {
      setError(describe(caught));
    }
  }

  return (
    <div className="card-surface flex flex-col gap-4 px-4 py-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="meta">tuner token</span>
          <input
            type="password"
            value={token}
            onChange={(event) => saveToken(event.target.value)}
            placeholder="TUNER_TOKEN"
            className="w-56 rounded-md border border-line bg-transparent px-2 py-1 font-mono text-xs focus:border-accent focus:outline-none"
          />
        </label>
        <button type="button" onClick={check} className="card-lift px-3 py-1.5 text-xs">
          check status
        </button>
        <button type="button" onClick={loadProfile} className="card-lift px-3 py-1.5 text-xs">
          profile index
        </button>
      </div>
      <p className="text-xs leading-relaxed text-muted-foreground">
        Leave the token blank if <span className="font-mono">TUNER_TOKEN</span> is unset on the API.
        It is held for this tab only, never written into the build.
      </p>

      {health && (
        <div className="flex flex-wrap gap-x-6 gap-y-1 border-t border-line pt-3 text-xs">
          <Fact label="cluster" value={health.elasticsearch} />
          <Fact label="configured" value={health.configured ? "yes" : "no"} />
          <Fact label="state" value={health.busy ? "busy" : "idle"} />
          <Fact label="fitted models" value={String(health.fitted_models.length)} />
        </div>
      )}

      {profile && (
        <div className="flex flex-wrap gap-x-6 gap-y-1 border-t border-line pt-3 text-xs">
          <Fact label="index" value={profile.index} />
          <Fact label="field" value={profile.field} />
          <Fact
            label="tunable knobs"
            value={profile.tunable_knobs.map((knob) => knob.name).join(", ") || "none"}
          />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-4 border-t border-line pt-3">
        <NumberField
          label="k"
          value={config.k}
          min={1}
          max={1000}
          onChange={(k) => setConfig((p) => ({ ...p, k }))}
        />
        <NumberField
          label="probes"
          value={config.probe_queries}
          min={1}
          max={500}
          onChange={(probe_queries) => setConfig((p) => ({ ...p, probe_queries }))}
        />
        <NumberField
          label="design"
          value={config.design_points}
          min={3}
          max={200}
          onChange={(design_points) => setConfig((p) => ({ ...p, design_points }))}
        />
        <NumberField
          label="rounds"
          value={config.rounds}
          min={0}
          max={20}
          onChange={(rounds) => setConfig((p) => ({ ...p, rounds }))}
        />
        <NumberField
          label="max configs"
          value={config.max_measurements}
          min={3}
          max={400}
          onChange={(max_measurements) => setConfig((p) => ({ ...p, max_measurements }))}
        />
      </div>

      <div className="flex flex-wrap items-center gap-4">
        <OptionalField
          label="target recall"
          value={config.target_recall}
          min={0.01}
          max={1}
          step={0.01}
          onChange={(target_recall) => setConfig((p) => ({ ...p, target_recall }))}
        />
        <OptionalField
          label="latency budget ms"
          value={config.latency_budget_ms}
          min={1}
          max={100000}
          step={1}
          onChange={(latency_budget_ms) => setConfig((p) => ({ ...p, latency_budget_ms }))}
        />
      </div>

      <p className="text-xs leading-relaxed text-muted-foreground">
        {config.target_recall === null && config.latency_budget_ms === null
          ? "No constraint set: the run maps the recall/latency frontier and recommends the knee."
          : "With a constraint set, the run returns the cheapest configuration that still satisfies it."}
      </p>

      <div className="flex items-center justify-between gap-4 border-t border-line pt-3">
        <p className="meta">
          {running
            ? `running · ${elapsed}s elapsed`
            : `up to ${config.max_measurements} configurations, real searches`}
        </p>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={forget}
            disabled={running}
            className="card-lift px-3 py-1.5 text-xs disabled:opacity-30"
          >
            discard measurements
          </button>
          {running ? (
            <button
              type="button"
              onClick={() => abort.current?.abort()}
              className="card-lift px-4 py-2 text-xs"
            >
              stop watching
            </button>
          ) : (
            <button
              type="button"
              onClick={run}
              disabled={health?.busy}
              className="rounded-md bg-accent px-4 py-2 text-xs text-accent-foreground transition-opacity duration-200 disabled:opacity-30"
            >
              run optimizer
            </button>
          )}
        </div>
      </div>

      {error && <p className="text-xs text-muted-foreground">{error}</p>}
      {notice && <p className="text-xs text-muted-foreground">{notice}</p>}

      {result && <Result result={result} />}
    </div>
  );
}

function Result({ result }: { result: OptimizeResult }) {
  const recommended = result.recommended;
  return (
    <div className="flex flex-col gap-3 border-t border-line pt-3">
      <div className="flex flex-wrap gap-x-6 gap-y-1 text-xs">
        <Fact label="objective" value={result.objective_met ? "met" : "missed"} />
        <Fact label="configs" value={String(result.configs_measured)} />
        <Fact label="searches" value={result.searches_issued.toLocaleString()} />
        <Fact label="elapsed" value={`${result.elapsed_seconds}s`} />
        <Fact label="model" value={result.model.verdict} />
      </div>

      {recommended ? (
        <div className="flex flex-col gap-1">
          <p className="meta">recommended</p>
          <p className="font-mono text-xs tabular-nums">
            {Object.entries(recommended.config)
              .map(([key, value]) => `${key}=${value}`)
              .join("  ")}
          </p>
          <p className="text-xs text-muted-foreground">
            recall@{result.k} {recommended.recall_mean} · {recommended.took_mean_ms}ms mean ·{" "}
            {recommended.took_p90_ms}ms p90
            {result.speedup_vs_baseline ? ` · ${result.speedup_vs_baseline}x vs baseline` : ""}
          </p>
          <p className="text-xs leading-relaxed text-muted-foreground">
            {result.recommendation_reason}
          </p>
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">
          No configuration satisfied the objective. Loosen the constraint or raise max configs.
        </p>
      )}

      {/* Surfaced rather than hidden: the caveats say when a number should not
          be quoted, which is exactly when someone is about to quote it. */}
      {result.caveats?.length > 0 && (
        <ul className="flex flex-col gap-1 border-t border-line pt-2">
          {result.caveats.map((caveat) => (
            <li key={caveat} className="text-xs leading-relaxed text-muted-foreground">
              — {caveat}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <span className="flex gap-2">
      <span className="meta">{label}</span>
      <span className="font-mono tabular-nums">{value}</span>
    </span>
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
        className="w-24 rounded-md border border-line bg-transparent px-2 py-1 font-mono text-xs tabular-nums focus:border-accent focus:outline-none"
      />
    </label>
  );
}

/** A bound that is either off or a number. Null is meaningfully different from
 *  zero here — it means "no constraint", not "a constraint of nothing". */
function OptionalField({
  label,
  value,
  min,
  max,
  step,
  onChange,
}: {
  label: string;
  value: number | null;
  min: number;
  max: number;
  step: number;
  onChange: (value: number | null) => void;
}) {
  return (
    <label className="flex items-center gap-2">
      <input
        type="checkbox"
        checked={value !== null}
        onChange={(event) => onChange(event.target.checked ? min : null)}
        className="accent-accent"
      />
      <span className="meta">{label}</span>
      <input
        type="number"
        value={value ?? ""}
        disabled={value === null}
        min={min}
        max={max}
        step={step}
        onChange={(event) => {
          const next = Number(event.target.value);
          if (Number.isFinite(next)) onChange(Math.min(Math.max(next, min), max));
        }}
        className="w-24 rounded-md border border-line bg-transparent px-2 py-1 font-mono text-xs tabular-nums focus:border-accent focus:outline-none disabled:opacity-30"
      />
    </label>
  );
}

function describe(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.status === 401) return "Wrong or missing X-Tuner-Token.";
    if (caught.status === 409)
      return "A run is already in progress; overlapping runs corrupt each other's latency.";
    if (caught.status === 503) return `Optimizer unavailable: ${caught.message}`;
    return `${caught.status}: ${caught.message}`;
  }
  return "Could not reach the API.";
}
