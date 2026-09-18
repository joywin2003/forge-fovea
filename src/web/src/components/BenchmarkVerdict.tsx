"use client";

import { formatMs, formatPercent } from "@/lib/format";
import { MODES } from "@/lib/modes";
import type { BenchmarkRun } from "@/lib/types";

/** The reading, in words, above the charts that support it.
 *
 *  A dashboard that opens with six plots makes the reader derive the conclusion
 *  the author already knows. This states it — which mode found the most, which
 *  answered fastest — and then the charts below are there to be disagreed with.
 *
 *  It is also where the sample size is admitted. The generated probe set is six
 *  queries, so one probe moving is 16.7 points of recall; a claim that one mode
 *  beats another by less than that is noise, and the note says so rather than
 *  leaving a confident-looking number to speak for itself.
 */
export default function BenchmarkVerdict({ runs }: { runs: BenchmarkRun[] }) {
  const scored = runs.filter((run) => run.summary.recall_at_k !== null);
  const best = scored.reduce<BenchmarkRun | null>(
    (leader, run) =>
      leader === null ||
      (run.summary.recall_at_k as number) > (leader.summary.recall_at_k as number)
        ? run
        : leader,
    null
  );
  const fastest = runs.reduce<BenchmarkRun | null>(
    (leader, run) =>
      leader === null || run.summary.latency_ms.p95 < leader.summary.latency_ms.p95 ? run : leader,
    null
  );

  // A tie on recall is the common case on six probes, and calling one of two
  // equal modes "best" would be an artefact of list order.
  const tied =
    best !== null &&
    scored.filter((run) => run.summary.recall_at_k === best.summary.recall_at_k).length > 1;

  const probes = runs[0].summary.scored_queries;
  const oneProbe = probes > 0 ? 1 / probes : 0;

  return (
    <div className="card-surface flex flex-col gap-4 px-5 py-5 sm:flex-row sm:items-start sm:gap-8">
      {best !== null && !tied && (
        <div className="shrink-0">
          <p className="meta">best recall@{best.k}</p>
          {/* The hero figure: proportional digits, same sans as everything
              else. Tabular figures make a large number look loose. */}
          <p className="mt-1 text-5xl leading-none tracking-tight text-foreground">
            {formatPercent(best.summary.recall_at_k)}
          </p>
          <p className="mt-2 flex items-center gap-1.5">
            <span
              aria-hidden
              className="h-2 w-2 rounded-[2px]"
              style={{ backgroundColor: MODES[best.mode].color }}
            />
            <span className="font-mono text-[11px] text-muted-foreground">
              {MODES[best.mode].title}
            </span>
          </p>
        </div>
      )}

      <div className="flex flex-col gap-2 text-sm leading-relaxed text-muted-foreground">
        <p>
          {scored.length === 0 ? (
            <>
              These probes carry no ground truth, so nothing here measures whether retrieval found
              the right product — only how long each mode took.
            </>
          ) : tied ? (
            <>
              {scored.map((run) => MODES[run.mode].label).join(", ")} all found{" "}
              <strong className="text-foreground">
                {formatPercent(best?.summary.recall_at_k)}
              </strong>{" "}
              of the known products, so this run does not separate them on quality. It separates
              them on time.
            </>
          ) : (
            <>
              <strong className="text-foreground">{MODES[best!.mode].title}</strong> found the known
              product for{" "}
              <strong className="text-foreground">
                {formatPercent(best!.summary.recall_at_k)}
              </strong>{" "}
              of the probes — the most of the {runs.length} modes measured.
            </>
          )}
        </p>

        {fastest !== null && (
          <p>
            <strong className="text-foreground">{MODES[fastest.mode].title}</strong> answered
            fastest at{" "}
            <strong className="text-foreground">
              {formatMs(fastest.summary.latency_ms.p95)}
            </strong>{" "}
            p95
            {best !== null && fastest.mode !== best.mode && !tied && (
              <>
                {" "}
                — so the {formatPercent((best.summary.recall_at_k as number) - (fastest.summary.recall_at_k as number))} of extra recall above costs{" "}
                {formatMs(best.summary.latency_ms.p95 - fastest.summary.latency_ms.p95)} in the tail
              </>
            )}
            .
          </p>
        )}

        {probes > 0 && (
          <p className="text-xs text-faint">
            {probes} scored {probes === 1 ? "probe" : "probes"}, so one probe changing its mind is{" "}
            {formatPercent(oneProbe)} of recall. Treat a gap smaller than that as noise.
          </p>
        )}
      </div>
    </div>
  );
}
