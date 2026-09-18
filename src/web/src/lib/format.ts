/** Display helpers. Embedding is cheap enough that a per-ingest cost needs more
 *  than two decimals before it stops reading as zero. */

export function formatUsd(usd: number): string {
  if (usd === 0) return "$0.00";
  if (usd < 0.01) return `$${usd.toFixed(6)}`;
  return `$${usd.toFixed(2)}`;
}

export function formatInt(value: number): string {
  return value.toLocaleString("en-US");
}

export function formatMs(ms: number): string {
  return ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`;
}
