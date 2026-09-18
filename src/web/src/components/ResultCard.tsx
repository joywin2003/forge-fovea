import type { SearchResult } from "@/lib/types";

/** Rank, title, clamped description, score. The index holds nothing else — no
 *  price, brand or category — so there is nothing else to show. */
export default function ResultCard({ rank, result }: { rank: number; result: SearchResult }) {
  return (
    <article className="card-lift px-4 py-3.5">
      <div className="flex items-baseline gap-3">
        <span className="font-mono text-[11px] tabular-nums text-faint">
          {String(rank).padStart(2, "0")}
        </span>
        <h3 className="flex-1 text-sm font-medium leading-snug">{result.title}</h3>
        <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
          {result.score.toFixed(3)}
        </span>
      </div>
      <p className="mt-1.5 line-clamp-2 pl-[1.9rem] text-sm text-muted-foreground">
        {result.description}
      </p>
      <p className="meta mt-2 pl-[1.9rem]">{result.product_id}</p>
    </article>
  );
}
