"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useRole } from "@/lib/role";
import type { Settings } from "@/lib/types";

/** K is the one retrieval control that is ours. The model, dimensions and index
 *  follow from how the backend indexed the data, so they are reported here
 *  rather than configured. */
export default function RetrievalSettings({
  settings,
  onChange,
}: {
  settings: Settings | null;
  onChange: (settings: Settings) => void;
}) {
  const { role } = useRole();
  const [draft, setDraft] = useState<string>("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const current = settings?.k;
  const value = draft === "" ? (current?.toString() ?? "") : draft;
  const parsed = Number(value);
  const dirty = Number.isInteger(parsed) && parsed >= 1 && parsed <= 50 && parsed !== current;

  async function save() {
    if (!dirty) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateSettings(role, parsed);
      onChange(updated);
      setDraft("");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "could not save");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="card-surface p-4">
      <div className="flex flex-wrap items-end gap-4">
        <label className="flex flex-col gap-2">
          <span className="meta">results per query (k)</span>
          <input
            type="number"
            min={1}
            max={50}
            value={value}
            onChange={(event) => setDraft(event.target.value)}
            className="w-24 rounded-md border border-white/10 bg-muted/40 px-3 py-1.5 font-mono text-sm tabular-nums focus:outline-none"
          />
        </label>
        <button
          type="button"
          onClick={() => void save()}
          disabled={!dirty || saving}
          className="rounded-md bg-accent px-3 py-2 font-mono text-[11px] uppercase tracking-[0.12em] text-accent-foreground transition-opacity duration-200 disabled:opacity-30"
        >
          {saving ? "saving" : "save"}
        </button>
        <p className="meta flex-1 text-right">
          {settings ? `${settings.embedding_model} · ${settings.dims}d · ${settings.index}` : ""}
        </p>
      </div>
      {error && <p className="mt-3 text-sm text-muted-foreground">{error}</p>}
    </div>
  );
}
