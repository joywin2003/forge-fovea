import { ArrowUpRightIcon } from "@phosphor-icons/react";
import type { SearchResult } from "@/lib/types";

/** One product. The index holds nothing else — no price, brand or category —
 *  so the card earns its space through hierarchy rather than more fields.
 *
 *  `pitch`, `url` and `best` arrive later from /search/assist and are all
 *  optional: the card renders as soon as retrieval returns and the model's copy
 *  fills in when it lands, so nothing shifts except within this block.
 *
 *  `relative` is the score as a fraction of the top hit's. The raw number is
 *  RRF output — 0.016 against 0.014 — which is unreadable as a quantity but
 *  perfectly readable as a bar. The figure stays in the title attribute for
 *  anyone who wants it. */
export default function ResultCard({
  rank,
  result,
  pitch,
  url,
  best = false,
  relative = 1,
}: {
  rank: number;
  result: SearchResult;
  pitch?: string;
  url?: string;
  best?: boolean;
  relative?: number;
}) {
  const card = (
    <>
      <div className="flex items-start gap-3.5">
        <span
          className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md font-mono text-[10px] tabular-nums ${
            best ? "bg-accent text-accent-foreground" : "bg-muted text-faint"
          }`}
        >
          {rank}
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex items-start gap-3">
            <h3 className="line-clamp-2 flex-1 text-[0.9375rem] font-medium leading-snug tracking-tight">
              {result.title}
            </h3>
            {best && (
              <span className="mt-0.5 shrink-0 rounded-full border border-accent/40 px-2 py-0.5 font-mono text-[10px] uppercase tracking-[0.12em] text-accent">
                best fit
              </span>
            )}
          </div>

          {result.description && (
            <p className="mt-1.5 line-clamp-2 text-[0.8125rem] leading-relaxed text-muted-foreground">
              {result.description}
            </p>
          )}

          {pitch && (
            <p className="mt-2.5 border-l-2 border-accent/30 pl-3 text-[0.8125rem] leading-relaxed text-foreground/90">
              {pitch}
            </p>
          )}

          <div className="mt-3 flex items-center gap-3">
            {/* Relevance, relative to the top hit. aria-hidden because the
                same information is in the title attribute as a number, and a
                bar announced as "presentation" adds nothing to a screen
                reader. */}
            <span
              className="h-[3px] w-16 shrink-0 overflow-hidden rounded-full bg-muted"
              title={`score ${result.score.toFixed(4)}`}
              aria-hidden
            >
              <span
                className="block h-full rounded-full bg-faint"
                style={{ width: `${Math.max(6, Math.round(relative * 100))}%` }}
              />
            </span>
            <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-faint">
              {result.product_id}
            </span>
            {url && (
              <span className="ml-auto inline-flex shrink-0 items-center gap-1 font-mono text-[10px] uppercase tracking-[0.12em] text-faint transition-colors duration-200 group-hover:text-foreground">
                amazon
                <ArrowUpRightIcon size={10} weight="bold" />
              </span>
            )}
          </div>
        </div>
      </div>
    </>
  );

  // The whole card is the hit target once there is somewhere to go, rather
  // than a small text link inside it.
  return url ? (
    <a
      href={url}
      target="_blank"
      // noreferrer as well as noopener: this leaves the app for a third party,
      // and there is no reason to hand it the referring URL.
      rel="noopener noreferrer"
      className={`card-lift group block px-4 py-4 ${best ? "border-accent/40" : ""}`}
    >
      {card}
    </a>
  ) : (
    <article className={`card-lift group px-4 py-4 ${best ? "border-accent/40" : ""}`}>
      {card}
    </article>
  );
}
