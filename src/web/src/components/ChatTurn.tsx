import Reveal from "./Reveal";
import ResultCard from "./ResultCard";
import { formatUsd } from "@/lib/format";
import type { SearchResponse } from "@/lib/types";

export function UserTurn({ text }: { text: string }) {
  return (
    <Reveal className="flex justify-end">
      <p className="max-w-[80%] whitespace-pre-wrap text-sm leading-relaxed">{text}</p>
    </Reveal>
  );
}

export function AssistantTurn({ response }: { response: SearchResponse }) {
  const detail = response.retrieval;
  return (
    <Reveal>
      <div className="border-l border-line pl-4">
        <p className="text-sm leading-relaxed text-muted-foreground">{response.answer}</p>
        {/* The mode is read off the response rather than hardcoded: it is a
            request parameter, and labelling a bm25 run "hybrid" would misreport
            what produced these results. */}
        <p className="meta mt-2">
          {detail?.mode ?? "hybrid"} · {response.took_ms}ms · k={response.k}
          {detail && (
            <>
              {" "}
              · es {detail.es_took_ms}ms · embed {Math.round(detail.embed_ms)}ms
              {detail.cached_vector && " (cached)"} · {formatUsd(detail.cost_usd)}/query
            </>
          )}
        </p>

        {response.results.length > 0 && (
          <div className="mt-4 flex flex-col gap-2">
            {response.results.map((result, index) => (
              <ResultCard key={result.product_id} rank={index + 1} result={result} />
            ))}
          </div>
        )}
      </div>
    </Reveal>
  );
}

export function FailedTurn({ message }: { message: string }) {
  return (
    <Reveal>
      <div className="border-l border-line pl-4">
        <p className="text-sm leading-relaxed text-muted-foreground">Search failed: {message}</p>
      </div>
    </Reveal>
  );
}

/** Pulsing meta line plus skeleton cards, so the column does not jump when the
 *  results land. */
export function PendingTurn({ k }: { k: number }) {
  return (
    <div className="border-l border-line pl-4">
      <p className="meta animate-pulse">searching</p>
      <div className="mt-4 flex flex-col gap-2">
        {Array.from({ length: Math.min(k, 3) }).map((_, index) => (
          <div key={index} className="card-surface h-[4.75rem] animate-pulse opacity-60" />
        ))}
      </div>
    </div>
  );
}
