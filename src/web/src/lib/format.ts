/** Display helpers. Embedding is cheap enough that a per-query cost needs many
 *  decimals before it stops reading as zero — a cost panel that renders every
 *  figure as "$0.00" tells you nothing. */

export function formatUsd(usd: number): string {
  if (usd === 0) return "$0.00";
  if (usd < 0.01) {
    // Trailing zeros stripped so the significant digits are what the eye lands
    // on: "$0.000000143", not "$0.000000143000".
    const fixed = usd.toFixed(9).replace(/0+$/, "").replace(/\.$/, "");
    return `$${fixed}`;
  }
  return `$${usd.toFixed(2)}`;
}

export function formatInt(value: number): string {
  return value.toLocaleString("en-US");
}

/** Sub-millisecond differences are noise on a loaded single-node cluster, so
 *  milliseconds are shown to one decimal at most. */
export function formatMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`;
  return ms >= 10 ? `${Math.round(ms)}ms` : `${ms.toFixed(1)}ms`;
}

export function formatBytes(bytes: number): string {
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const exponent = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / 1024 ** exponent;
  return `${value.toFixed(value >= 100 || exponent === 0 ? 0 : 1)} ${units[exponent]}`;
}

/** null means unmeasurable — a probe set with no ground truth has no recall —
 *  and must not render as 0%. */
export function formatPercent(fraction: number | null | undefined): string {
  if (fraction === null || fraction === undefined) return "—";
  return `${(fraction * 100).toFixed(1)}%`;
}

export function formatRatio(value: number | null | undefined, digits = 3): string {
  if (value === null || value === undefined) return "—";
  return value.toFixed(digits);
}

/** ISO8601 UTC from the API into something readable in local time. */
export function formatTimestamp(ts: string | null | undefined): string {
  if (!ts) return "—";
  const date = new Date(ts.endsWith("Z") ? ts : `${ts}Z`);
  if (Number.isNaN(date.getTime())) return ts;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}
