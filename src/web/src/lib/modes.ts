/** One place that knows what the three retrieval modes are called, what colour
 *  they wear, and what they actually do.
 *
 *  Colour follows the mode, never its position in a chart. A run where `bm25`
 *  fails and drops out must not repaint `knn` — a reader who learned that
 *  orange is DiskBBQ kNN keeps that for the whole session.
 */

import type { RetrievalMode } from "./types";

export type ModeMeta = {
  mode: RetrievalMode;
  /** Short form, used on axes and legends where space is scarce. */
  label: string;
  /** What the mode is, in the vocabulary a reader of this page would use. */
  title: string;
  /** The one-line mechanism. */
  mechanism: string;
  /** What it is good and bad at — the reason the comparison exists. */
  tradeoff: string;
  color: string;
};

/** Fixed order, so a mode never moves between columns from one run to the next,
 *  and so hue assignment is stable. */
export const MODE_ORDER: RetrievalMode[] = ["hybrid", "knn", "bm25"];

export const MODES: Record<RetrievalMode, ModeMeta> = {
  hybrid: {
    mode: "hybrid",
    label: "hybrid",
    title: "RRF hybrid",
    mechanism:
      "BM25 and kNN each rank the corpus independently, then reciprocal rank fusion merges the two orderings.",
    tradeoff:
      "Fusion uses rank and never the scores — BM25 is unbounded and cosine is not, so summing them would let whichever scale happens to be larger win. The fusion window is deeper than k, so a document one retriever put 12th and the other put 3rd can still surface. Two retrievals per query, so it is the slowest of the three.",
    color: "var(--chart-hybrid)",
  },
  knn: {
    mode: "knn",
    label: "kNN · DiskBBQ",
    title: "DiskBBQ kNN",
    mechanism:
      "Approximate nearest neighbours over the 1024-dim embedding field, cosine, with the vectors quantised and kept on disk.",
    tradeoff:
      "DiskBBQ keeps compressed vectors on disk and rescores a candidate list, so a large index does not need every full-precision vector resident in memory. It matches meaning rather than words, which is why it finds a paraphrase — and why it can miss an exact model number that BM25 would hit outright.",
    color: "var(--chart-knn)",
  },
  bm25: {
    mode: "bm25",
    label: "bm25",
    title: "BM25 lexical",
    mechanism: "Elasticsearch's own BM25 over the title and description fields, title boosted ×2.",
    tradeoff:
      "Word overlap only: no vector, and no embedding call at all, which makes it the cheapest and usually the fastest. It is also the one that goes blind the moment a shopper describes a product in words the catalog does not use.",
    color: "var(--chart-bm25)",
  },
};

export function modeMeta(mode: string): ModeMeta | undefined {
  return MODES[mode as RetrievalMode];
}

export function modeColor(mode: string): string {
  return modeMeta(mode)?.color ?? "hsl(var(--faint))";
}

export function modeLabel(mode: string): string {
  return modeMeta(mode)?.label ?? mode;
}

/** Rank buckets, as an ordered scale rather than four identities: one hue in
 *  monotone steps, so the order is visible in the colour. */
export const RANK_BUCKETS = [
  { key: "top", label: "rank 1", color: "var(--rank-top)" },
  { key: "near", label: "rank 2–3", color: "var(--rank-near)" },
  { key: "deep", label: "rank 4+", color: "var(--rank-deep)" },
  { key: "missed", label: "missed", color: "var(--rank-missed)" },
] as const;

export type RankBucketKey = (typeof RANK_BUCKETS)[number]["key"];

/** Which bucket a probe's result falls in. `null` rank means the known product
 *  was not in the top k at all. */
export function rankBucket(rank: number | null): RankBucketKey {
  if (rank === null) return "missed";
  if (rank <= 1) return "top";
  if (rank <= 3) return "near";
  return "deep";
}
