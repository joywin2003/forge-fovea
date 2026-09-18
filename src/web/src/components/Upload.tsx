"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { UploadSimpleIcon } from "@phosphor-icons/react";
import { api, ApiError } from "@/lib/api";
import { formatInt, formatMs, formatUsd } from "@/lib/format";
import { parseDocuments, type ParseResult } from "@/lib/parse";
import { useRole } from "@/lib/role";
import { cn } from "@/lib/utils";
import type { JobStatus } from "@/lib/types";
import ProgressBar from "./ProgressBar";

const POLL_MS = 500;
const PREVIEW_ROWS = 4;
// A running job lives in the API's process, so a reload can pick it back up.
const JOB_KEY = "fovea.job";

export default function Upload({ onSettled }: { onSettled: () => void }) {
  const { role } = useRole();
  const [text, setText] = useState("");
  const [parsed, setParsed] = useState<ParseResult | null>(null);
  const [dragging, setDragging] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback((content: string) => {
    setText(content);
    setParsed(parseDocuments(content));
    setJob(null);
    setJobId(null);
    setError(null);
  }, []);

  async function readFile(file: File) {
    load(await file.text());
  }

  async function start() {
    if (!parsed?.rows.length) return;
    setError(null);
    try {
      const accepted = await api.startIngest(role, parsed.rows);
      window.localStorage.setItem(JOB_KEY, accepted.job_id);
      setJobId(accepted.job_id);
      setJob(null);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "could not start the ingest");
    }
  }

  // Resume whatever was running before a reload. If the API restarted the job
  // is gone (state is in-process), which reads as a 404 and clears cleanly.
  useEffect(() => {
    const stored = window.localStorage.getItem(JOB_KEY);
    if (stored) setJobId(stored);
  }, []);

  // Poll while a job is open. Chained timeouts rather than an interval, so a
  // slow response cannot queue requests behind itself.
  useEffect(() => {
    if (!jobId || role !== "admin") return;

    let timer: ReturnType<typeof setTimeout>;
    let cancelled = false;

    const tick = async () => {
      try {
        const status = await api.job(role, jobId);
        if (cancelled) return;
        setJob(status);
        if (status.status === "complete" || status.status === "failed") {
          window.localStorage.removeItem(JOB_KEY);
          setJobId(null);
          onSettled();
          return;
        }
      } catch (caught) {
        if (cancelled) return;
        window.localStorage.removeItem(JOB_KEY);
        setJobId(null);
        setError(caught instanceof ApiError ? caught.message : "lost the job");
        return;
      }
      timer = setTimeout(() => void tick(), POLL_MS);
    };

    void tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [jobId, role, onSettled]);

  const running = jobId !== null || job?.status === "running" || job?.status === "queued";

  return (
    <div className="flex flex-col gap-4">
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          const file = event.dataTransfer.files?.[0];
          if (file) void readFile(file);
        }}
        className={cn(
          "card-surface flex flex-col items-center gap-2 border-dashed px-6 py-8 text-center transition-colors duration-200",
          dragging ? "border-white/30 bg-muted/40" : "border-white/10"
        )}
      >
        <UploadSimpleIcon size={20} className="text-faint" />
        <p className="text-sm text-muted-foreground">
          Drop a JSON or CSV file, or{" "}
          <button type="button" className="link" onClick={() => fileInput.current?.click()}>
            choose one
          </button>
          .
        </p>
        <p className="meta">product_id · title · description</p>
        <input
          ref={fileInput}
          type="file"
          accept=".json,.csv,application/json,text/csv"
          className="hidden"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) void readFile(file);
          }}
        />
      </div>

      <textarea
        value={text}
        onChange={(event) => load(event.target.value)}
        rows={4}
        placeholder='Or paste rows here — [{"product_id": "B0...", "title": "...", "description": "..."}]'
        aria-label="Paste documents"
        className="card-surface resize-y p-3 font-mono text-[11px] leading-relaxed placeholder:text-faint focus:outline-none"
      />

      {parsed?.error && <p className="text-sm text-muted-foreground">{parsed.error}</p>}

      {parsed && parsed.rows.length > 0 && (
        <div className="card-surface divide-y divide-line">
          <div className="flex items-center justify-between gap-4 px-4 py-2.5">
            <p className="meta">
              {formatInt(parsed.rows.length)} rows parsed
              {parsed.skipped > 0 ? ` · ${formatInt(parsed.skipped)} skipped` : ""}
            </p>
            <button
              type="button"
              onClick={() => void start()}
              disabled={running}
              className="rounded-md bg-accent px-3 py-1.5 font-mono text-[11px] uppercase tracking-[0.12em] text-accent-foreground transition-opacity duration-200 disabled:opacity-30"
            >
              {running ? "ingesting" : "embed and index"}
            </button>
          </div>
          {parsed.rows.slice(0, PREVIEW_ROWS).map((row) => (
            <div key={row.product_id} className="px-4 py-2.5">
              <p className="flex items-baseline gap-3 text-sm">
                <span className="font-mono text-[11px] text-faint">{row.product_id}</span>
                <span className="flex-1 truncate">{row.title}</span>
              </p>
            </div>
          ))}
          {parsed.rows.length > PREVIEW_ROWS && (
            <p className="meta px-4 py-2.5">+{formatInt(parsed.rows.length - PREVIEW_ROWS)} more</p>
          )}
        </div>
      )}

      {job && (
        <div className="card-surface flex flex-col gap-3 p-4">
          <div className="flex items-baseline justify-between gap-4">
            <p className="meta">
              {job.status}
              {job.stage ? ` · ${job.stage}` : ""}
            </p>
            <p className="font-mono text-[11px] tabular-nums text-muted-foreground">
              {Math.round(job.progress * 100)}%
            </p>
          </div>
          <ProgressBar progress={job.progress} />

          {job.status === "complete" ? (
            <dl className="mt-1 grid grid-cols-2 gap-x-4 gap-y-1.5 sm:grid-cols-4">
              <Figure label="indexed" value={formatInt(job.embedded)} />
              <Figure label="failed" value={formatInt(job.failed)} />
              <Figure label="elapsed" value={job.took_ms === null ? "—" : formatMs(job.took_ms)} />
              <Figure
                label="this ingest"
                value={job.cost ? formatUsd(job.cost.usd) : "—"}
                hint={job.cost ? `${formatInt(job.cost.tokens)} tokens` : undefined}
              />
            </dl>
          ) : (
            <p className="meta">
              {formatInt(job.embedded)} embedded
              {job.failed > 0 ? ` · ${formatInt(job.failed)} failed` : ""}
            </p>
          )}

          {job.error && <p className="text-sm text-muted-foreground">{job.error}</p>}
        </div>
      )}

      {error && <p className="text-sm text-muted-foreground">{error}</p>}
    </div>
  );
}

function Figure({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div>
      <dt className="meta">{label}</dt>
      <dd className="mt-1 font-mono text-sm tabular-nums">
        {value}
        {hint ? <span className="ml-2 text-[11px] text-faint">{hint}</span> : null}
      </dd>
    </div>
  );
}
