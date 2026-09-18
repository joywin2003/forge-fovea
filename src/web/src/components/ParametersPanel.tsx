import type { ParametersResponse } from "@/lib/types";

/** Read-only. The backend tunes these itself and reports what it settled on;
 *  there is deliberately no control here over any of them. */
export default function ParametersPanel({ data }: { data: ParametersResponse | null }) {
  const entries = Object.entries(data?.parameters ?? {});

  return (
    <div className="card-surface divide-y divide-line">
      {entries.length === 0 ? (
        <p className="px-4 py-4 text-sm text-muted-foreground">
          The backend has not reported any parameters yet.
        </p>
      ) : (
        entries.map(([key, value]) => (
          <div key={key} className="flex items-baseline justify-between gap-4 px-4 py-2.5">
            <span className="font-mono text-[11px] text-faint">{key}</span>
            <span className="font-mono text-[11px] tabular-nums text-foreground">
              {String(value)}
            </span>
          </div>
        ))
      )}
      <p className="meta px-4 py-2.5">
        {data?.tuned_at ? `tuned ${data.tuned_at}` : "defaults · no ingest has tuned these yet"}
      </p>
    </div>
  );
}
