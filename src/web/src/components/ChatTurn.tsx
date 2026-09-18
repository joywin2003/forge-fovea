"use client";

import { useState } from "react";
import { CaretDownIcon, SparkleIcon } from "@phosphor-icons/react";
import Reveal from "./Reveal";
import ResultCard from "./ResultCard";
import { formatMs, formatUsd } from "@/lib/format";
import type { AssistResponse, SearchResponse } from "@/lib/types";

/** Where the model's copy is in its own lifecycle, independent of the search.
 *  "failed" is not an error state for the turn: the results are already on
 *  screen and still useful without a summary. */
export type AssistState = "loading" | "ready" | "failed";

export function UserTurn({ text }: { text: string }) {
  return (
    <Reveal className="flex justify-end">
      <p className="max-w-[80%] rounded-2xl rounded-br-md bg-muted px-4 py-2.5 text-sm leading-relaxed">
        {text}
      </p>
    </Reveal>
  );
}

export function AssistantTurn({
  response,
  assist,
  assistState,
}: {
  response: SearchResponse;
  assist?: AssistResponse | null;
  assistState?: AssistState;
}) {
  const detail = response.retrieval;
  // Keyed by id rather than position: the model returns at most MAX_PRODUCTS
  // entries, so it is usually a shorter list than the results it describes.
  const pitches = new Map((assist?.products ?? []).map((p) => [p.product_id, p]));
  // Scores are only comparable within one response, so the bar is scaled to
  // this turn's best hit rather than any absolute range.
  const top = response.results[0]?.score ?? 0;

  return (
    <Reveal>
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-relaxed text-muted-foreground">{response.answer}</p>

        {assistState === "loading" && response.results.length > 0 && <SummarySkeleton />}
        {assistState === "ready" && assist?.explanation && <Summary assist={assist} />}

        {response.results.length > 0 && (
          <div className="flex flex-col gap-2">
            {response.results.map((result, index) => {
              const extra = pitches.get(result.product_id);
              return (
                <ResultCard
                  key={result.product_id}
                  rank={index + 1}
                  result={result}
                  pitch={extra?.pitch}
                  url={extra?.url}
                  best={assist?.best_product_id === result.product_id}
                  relative={top > 0 ? result.score / top : 1}
                />
              );
            })}
          </div>
        )}

        <Telemetry response={response} detail={detail} />
      </div>
    </Reveal>
  );
}

/** The model's copy. Visually the answer, so it leads — but labelled, because
 *  generated prose next to retrieved facts has to be distinguishable from
 *  them. */
function Summary({ assist }: { assist: AssistResponse }) {
  return (
    <Reveal>
      <div className="card-surface px-4 py-4">
        <p className="meta flex items-center gap-1.5 text-faint">
          <SparkleIcon size={11} weight="fill" />
          summary
        </p>
        <p className="mt-2.5 whitespace-pre-wrap text-sm leading-relaxed">{assist.explanation}</p>
        {assist.best_reason && (
          <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{assist.best_reason}</p>
        )}
        {/* Stated plainly rather than buried: the copy is written from the
            indexed text alone, which is a 2022 snapshot with no price or stock
            in it. */}
        <p className="meta mt-3 border-t border-line pt-3 normal-case tracking-normal">
          Written by Claude from the indexed product text. No live price or availability.
        </p>
      </div>
    </Reveal>
  );
}

/** Shaped like the summary it replaces, so nothing jumps when it lands. The
 *  Bedrock call takes several seconds, which is long enough that a single
 *  pulsing word reads as a stall. */
function SummarySkeleton() {
  return (
    <div className="card-surface px-4 py-4">
      <p className="meta flex items-center gap-1.5 animate-pulse text-faint">
        <SparkleIcon size={11} weight="fill" />
        summarising
      </p>
      <div className="mt-3 flex flex-col gap-2">
        <span className="block h-2.5 w-full animate-pulse rounded bg-muted" />
        <span className="block h-2.5 w-[92%] animate-pulse rounded bg-muted" />
        <span className="block h-2.5 w-[64%] animate-pulse rounded bg-muted" />
      </div>
    </div>
  );
}

/** Retrieval telemetry. Compact by default and expandable, rather than a wall
 *  of debug text above every answer: the numbers matter to this project, but
 *  they are not what a shopper is reading the page for. */
function Telemetry({
  response,
  detail,
}: {
  response: SearchResponse;
  detail: SearchResponse["retrieval"];
}) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((previous) => !previous)}
        aria-expanded={open}
        className="meta inline-flex items-center gap-1.5 transition-colors duration-200 hover:text-muted-foreground"
      >
        {/* Read off the response rather than hardcoded: mode is a request
            parameter, and labelling a bm25 run "hybrid" would misreport what
            produced these results. */}
        {detail?.mode ?? "hybrid"} · {formatMs(response.took_ms)} · k={response.k}
        <CaretDownIcon
          size={10}
          weight="bold"
          className={`transition-transform duration-200 ${open ? "rotate-180" : ""}`}
        />
      </button>

      {open && detail && (
        <dl className="mt-2.5 flex flex-wrap gap-x-6 gap-y-1.5 border-l border-line pl-3">
          <Stat label="elastic" value={formatMs(detail.es_took_ms)} />
          <Stat
            label="embed"
            value={`${formatMs(detail.embed_ms)}${detail.cached_vector ? " cached" : ""}`}
          />
          <Stat label="index" value={detail.index} />
          <Stat label="candidates" value={String(detail.num_candidates)} />
          <Stat label="priced" value={`${formatUsd(detail.cost_usd)}/query`} />
        </dl>
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline gap-2">
      <dt className="meta">{label}</dt>
      <dd className="font-mono text-[11px] tabular-nums text-muted-foreground">{value}</dd>
    </div>
  );
}

export function FailedTurn({ message }: { message: string }) {
  return (
    <Reveal>
      <div className="card-surface px-4 py-3.5">
        <p className="meta text-faint">search failed</p>
        <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{message}</p>
      </div>
    </Reveal>
  );
}

/** Pulsing meta line plus skeleton cards, so the column does not jump when the
 *  results land. */
export function PendingTurn({ k }: { k: number }) {
  return (
    <div className="flex flex-col gap-4">
      <p className="meta animate-pulse">searching</p>
      <div className="flex flex-col gap-2">
        {Array.from({ length: Math.min(k, 3) }).map((_, index) => (
          <div key={index} className="card-surface h-[5.5rem] animate-pulse opacity-60" />
        ))}
      </div>
    </div>
  );
}
